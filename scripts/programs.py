"""Inspect finalized Solana program versions and discover published interfaces."""

import argparse
import base64
import binascii
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from time import sleep
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zlib

from solders.pubkey import Pubkey

from evidence import rpc, valid_key
from solana_idl import diff_interfaces, interface_summary


UPGRADEABLE_LOADER = "BPFLoaderUpgradeab1e11111111111111111111111"
LOADER_V4 = "LoaderV411111111111111111111111111111111111"
NATIVE_LOADER = "NativeLoader1111111111111111111111111111111"
LEGACY_LOADERS = {"BPFLoader1111111111111111111111111111111111",
                  "BPFLoader2111111111111111111111111111111111"}
IDL_DISCRIMINATOR = sha256(b"internal:IdlAccount").digest()[:8]
MAX_IDL_SIZE = 4 * 1024 * 1024
EXPLORER = "https://explorer.solana.com/address/"
VERIFIED_BUILDS = "https://verify.osec.io/status/"


def account_bytes(record):
    if not isinstance(record, dict):
        raise RuntimeError("The provider did not return the account.")
    encoded = record.get("data")
    if not isinstance(encoded, list) or len(encoded) != 2 or encoded[1] != "base64":
        raise RuntimeError("The provider did not return base64 account data.")
    try:
        raw = base64.b64decode(encoded[0], validate=True)
    except (binascii.Error, TypeError, ValueError) as error:
        raise RuntimeError("Invalid base64 account data.") from error
    return raw


def snapshot(response, minimum=0):
    slot = (response.get("context") or {}).get("slot") if isinstance(response, dict) else None
    if type(slot) is not int or slot < minimum:
        raise RuntimeError("The provider did not return a finalized snapshot at the requested slot.")
    return slot, response.get("value")


def programdata_address(account):
    if account["owner"] != UPGRADEABLE_LOADER:
        return None
    raw = account_bytes(account)
    if len(raw) < 36 or raw[:4] != b"\x02\0\0\0":
        raise RuntimeError("The upgradeable program account does not reference valid ProgramData.")
    return str(Pubkey.from_bytes(raw[4:36]))


def deployed_version(account, data_address, data_account, context_slot):
    loader = account["owner"]
    raw = account_bytes(account)
    version = {"loader": loader, "slot": None, "programdata": data_address, "code_sha256": None,
               "executable_sha256": None,
               "account_sha256": sha256(raw).hexdigest(), "upgrade_authority": None}
    code = None
    if data_address:
        data = account_bytes(data_account)
        if (data_account["owner"] != loader or len(data) <= 45 or data[:4] != b"\x03\0\0\0"
                or data[12] not in (0, 1)):
            raise RuntimeError("ProgramData does not match the upgradeable loader layout.")
        version.update(state="deployed", slot=int.from_bytes(data[4:12], "little"),
                       upgrade_authority=str(Pubkey.from_bytes(data[13:45])) if data[12] else None)
        code = data[45:]
    elif loader == LOADER_V4:
        if len(raw) < 48:
            raise RuntimeError("The loader v4 deployment metadata is incomplete.")
        state = {0: "retracted", 1: "deployed", 2: "finalized"}.get(int.from_bytes(raw[40:48], "little"))
        if state is None:
            raise RuntimeError("The loader v4 deployment status is unknown.")
        authority = str(Pubkey.from_bytes(raw[8:40]))
        version.update(state=state, slot=int.from_bytes(raw[:8], "little"))
        if state == "finalized":
            version["next_version"] = authority
        else:
            version["upgrade_authority"] = authority
        code = raw[48:] or None
    elif loader in LEGACY_LOADERS:
        version["state"], code = "deployed", raw
    else:
        version["state"] = "native" if loader == NATIVE_LOADER else "unknown_loader"
    if version["slot"] is not None and version["slot"] > context_slot:
        raise RuntimeError("The deployment slot follows the provider's observation.")
    if code:
        version["code_sha256"] = sha256(code).hexdigest()
        version["executable_sha256"] = sha256(code.rstrip(b"\0")).hexdigest()
    return version


def reject_nonfinite(value):
    raise ValueError(f"Invalid JSON number {value}.")


def discover_interface(program, address, account):
    result = {"kind": "anchor_idl", "address": address, "source": EXPLORER + address,
              "status": "missing", "binding": "unverified"}
    if account is None:
        return result
    try:
        raw = account_bytes(account)
        if account.get("owner") != program or len(raw) < 44 or raw[:8] != IDL_DISCRIMINATOR:
            raise ValueError("IDL account owner or discriminator does not match the program.")
        length = int.from_bytes(raw[40:44], "little")
        if not 0 < length <= len(raw) - 44:
            raise ValueError("IDL payload length exceeds the account.")
        inflate = zlib.decompressobj()
        data = inflate.decompress(raw[44:44 + length], MAX_IDL_SIZE + 1)
        if len(data) > MAX_IDL_SIZE or not inflate.eof or inflate.unused_data:
            raise ValueError("IDL compression or size is invalid.")
        document = json.loads(data, parse_constant=reject_nonfinite)
        if not isinstance(document, dict) or not isinstance(document.get("instructions"), list):
            raise ValueError("The IDL has no instruction interface.")
        metadata = document.get("metadata")
        addresses = [document.get("address"), metadata.get("address") if isinstance(metadata, dict) else None]
        if any(value is not None and value != program for value in addresses):
            raise ValueError("The IDL declares a different program address.")
    except (RuntimeError, ValueError, UnicodeError, RecursionError, zlib.error) as error:
        return {**result, "status": "invalid", "reason": str(error)}
    return {**result, "status": "published", "sha256": sha256(data).hexdigest(),
            "authority": str(Pubkey.from_bytes(raw[8:40])), "definition": document}


def deployment_identity(deployment):
    return tuple(deployment[key] for key in ("loader", "programdata", "slot", "code_sha256", "state"))


def read_build_registry(program):
    request = Request(VERIFIED_BUILDS + program, headers={"User-Agent": "Casebook/0.1"})
    with urlopen(request, timeout=5) as response:
        return json.loads(response.read(65536))


def verified_source(program, deployment, lookup):
    evidence = {"source": VERIFIED_BUILDS + program}
    expected = deployment["executable_sha256"]
    if not expected:
        return {**evidence, "status": "no_executable_hash"}
    try:
        result = lookup(program)
        if not isinstance(result, dict):
            raise ValueError("The registry did not return a verification record.")
        if result.get("is_verified") is not True:
            return {**evidence, "status": "unverified"}
        if result.get("on_chain_hash") != expected or result.get("executable_hash") != expected:
            return {**evidence, "status": "deployment_mismatch"}
        url = urlsplit(result["repo_url"])
        commit = result["commit"]
        parts = url.path.strip("/").split("/")
        if (url.scheme != "https" or url.netloc != "github.com" or len(parts) < 2
                or not re.fullmatch("[a-f0-9]{40}", commit)
                or not all(re.fullmatch("[A-Za-z0-9_.-]+", part) and part not in (".", "..") for part in parts[:2])):
            return {**evidence, "status": "repository_unresolved", "executable_sha256": expected}
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return {**evidence, "status": "unavailable"}
    repo = "https://github.com/" + "/".join(parts[:2])
    return {**evidence, "status": "verified", "repository": repo, "commit": commit,
            "executable_sha256": expected, "pinned_source": f"{repo}/tree/{commit}"}


def record_observation(profile, store):
    store = Path(store).expanduser()
    store.parent.mkdir(parents=True, exist_ok=True)
    program, slot = profile["program"], profile["context_slot"]
    interface = profile["interface"]
    digest = interface.get("sha256")
    with closing(sqlite3.connect(store, timeout=10)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS program_observations (
                id INTEGER PRIMARY KEY, program TEXT NOT NULL, first_slot INTEGER NOT NULL,
                last_slot INTEGER NOT NULL, observation TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS program_interface_snapshots (
                sha256 TEXT PRIMARY KEY, summary TEXT NOT NULL
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS program_observation_order ON program_observations(program, last_slot)")
        db.execute("BEGIN IMMEDIATE")
        if digest and isinstance(interface.get("definition"), dict):
            summary = interface_summary(interface["definition"])
            if summary is not None:
                db.execute("INSERT OR IGNORE INTO program_interface_snapshots(sha256, summary) VALUES (?, ?)",
                           (digest, json.dumps(summary, sort_keys=True)))
        rows = db.execute("""
            SELECT id, first_slot, last_slot, observation FROM program_observations
            WHERE program = ? ORDER BY last_slot, id
        """, (program,)).fetchall()
        recorded = [json.loads(row[3]) for row in rows]
        revision = "first_observation"
        previous = recorded[-1] if recorded else None
        if rows and slot < rows[-1][2]:
            profile["revision"] = "older_snapshot"
            profile["newer_observation_slot"] = rows[-1][2]
            if digest:
                interface.update(status="needs_review", reason="The provider snapshot predates a recorded observation.")
        else:
            identity = deployment_identity(profile["deployment"])
            if previous is not None:
                revision = "unchanged"
                if identity != deployment_identity(previous["deployment"]):
                    revision = "deployment_changed"
                elif profile["deployment"] != previous["deployment"]:
                    revision = "deployment_metadata_changed"
                elif digest != previous["interface"].get("sha256"):
                    revision = "interface_changed"
            reused = digest is not None and any(
                entry["interface"].get("sha256") == digest and deployment_identity(entry["deployment"]) != identity
                for entry in recorded
            )
            if reused:
                interface["status"] = "needs_review"
                interface["reason"] = "This interface was already published before the deployment changed."
            observation = {
                "deployment": profile["deployment"], "stale_interface_sha256": digest if reused else None,
                "interface": {key: value for key, value in interface.items() if key != "definition"},
            }
            profile["revision"] = revision
            if rows and slot == rows[-1][2] and observation != previous:
                facts = {"address", "authority", "sha256"}
                if (observation["deployment"] != previous["deployment"] or not digest
                        or any(interface.get(key) != previous["interface"].get(key) for key in facts)):
                    raise RuntimeError("The provider returned conflicting finalized program data for the same slot.")
                db.execute("UPDATE program_observations SET observation = ? WHERE id = ?",
                           (json.dumps(observation, sort_keys=True), rows[-1][0]))
            elif observation == previous:
                db.execute("UPDATE program_observations SET last_slot = ? WHERE id = ?", (slot, rows[-1][0]))
            else:
                db.execute("""INSERT INTO program_observations(program, first_slot, last_slot, observation)
                              VALUES (?, ?, ?, ?)""", (program, slot, slot, json.dumps(observation, sort_keys=True)))
        history = db.execute("""
            SELECT first_slot, last_slot, observation FROM program_observations
            WHERE program = ? ORDER BY last_slot, id
        """, (program,)).fetchall()
        profile["history"] = [{"first_observed_slot": first, "last_observed_slot": last, **json.loads(details)}
                              for first, last, details in history]
        digests = {entry["interface"].get("sha256") for entry in profile["history"] if entry["interface"].get("sha256")}
        snapshots = {}
        if digests:
            placeholders = ",".join("?" for _ in digests)
            for sha, raw_summary in db.execute(
                f"SELECT sha256, summary FROM program_interface_snapshots WHERE sha256 IN ({placeholders})",
                tuple(digests),
            ):
                snapshots[sha] = json.loads(raw_summary)
        profile["upgrade_diffs"] = upgrade_diffs(profile["history"], snapshots)
    return profile


def upgrade_diffs(history, snapshots):
    """Build structured diffs across consecutive observed deployments or interfaces."""
    diffs = []
    for before, after in zip(history, history[1:]):
        b_dep, a_dep = before["deployment"], after["deployment"]
        b_if, a_if = before["interface"], after["interface"]
        b_sha, a_sha = b_if.get("sha256"), a_if.get("sha256")
        if_diff = (diff_interfaces(snapshots[b_sha], snapshots[a_sha])
                   if b_sha and a_sha and b_sha != a_sha and b_sha in snapshots and a_sha in snapshots else None)
        diffs.append({
            "from_slot": before["last_observed_slot"],
            "to_slot": after["first_observed_slot"],
            "deployment_slot_before": b_dep.get("slot"),
            "deployment_slot_after": a_dep.get("slot"),
            "code_changed": b_dep.get("executable_sha256") != a_dep.get("executable_sha256"),
            "executable_sha256_before": b_dep.get("executable_sha256"),
            "executable_sha256_after": a_dep.get("executable_sha256"),
            "authority_changed": b_dep.get("upgrade_authority") != a_dep.get("upgrade_authority"),
            "authority_before": b_dep.get("upgrade_authority"),
            "authority_after": a_dep.get("upgrade_authority"),
            "interface_changed": b_sha != a_sha,
            "interface_sha256_before": b_sha,
            "interface_sha256_after": a_sha,
            "interface_diff": if_diff,
        })
    return diffs


def inspect_program(program, *, read=None, store=None, source_lookup=None):
    if not valid_key(program, 32):
        raise ValueError("Enter a valid Solana program address.")
    read = read or rpc
    store = store if store is not None else os.environ.get("CASEBOOK_PROGRAM_STORE", Path.home() / ".casebook/programs.sqlite3")
    options = {"encoding": "base64", "commitment": "finalized"}
    initial_slot, account = snapshot(read("getAccountInfo", [
        program, {**options, "dataSlice": {"offset": 0, "length": 48}},
    ]))
    if account is None:
        raise LookupError("This program address is unavailable on mainnet.")
    if not account.get("executable") and account.get("owner") != LOADER_V4:
        raise ValueError("Enter the executable program address. This address holds program data or another account type.")
    data_address = programdata_address(account)
    pubkey = Pubkey.from_string(program)
    base, _ = Pubkey.find_program_address([], pubkey)
    idl_address = str(Pubkey.create_with_seed(base, "anchor:idl", pubkey))
    addresses = [program, *([data_address] if data_address else []), idl_address]
    slot, values = snapshot(read("getMultipleAccounts", [addresses, {**options, "minContextSlot": initial_slot}]), initial_slot)
    if not isinstance(values, list) or len(values) != len(addresses):
        raise RuntimeError("The provider did not return every account in the program snapshot.")
    accounts = dict(zip(addresses, values, strict=True))
    current = accounts[program]
    if (not isinstance(current, dict) or current.get("owner") != account.get("owner")
            or current.get("executable") != account.get("executable")
            or programdata_address(current) != data_address):
        raise RuntimeError("The program changed during the read. Retry on a new finalized snapshot.")
    profile = {
        "program": program, "source": EXPLORER + program, "context_slot": slot,
        "deployment": deployed_version(current, data_address, accounts.get(data_address), slot),
        "interface": discover_interface(program, idl_address, accounts[idl_address]),
    }
    profile = record_observation(profile, store)
    if source_lookup:
        profile["verified_source"] = verified_source(program, profile["deployment"], source_lookup)
    return profile


def watch_program(program, interval):
    if not valid_key(program, 32):
        raise ValueError("Enter a valid Solana program address.")
    if type(interval) is not int or interval < 1:
        raise ValueError("The watch interval must be a positive number of seconds.")
    previous, last_error = None, None
    while True:
        try:
            profile = inspect_program(program, source_lookup=read_build_registry)
            if profile["revision"] == "older_snapshot":
                raise RuntimeError("The provider snapshot predates the last recorded observation.")
        except (LookupError, ValueError, RuntimeError, OSError, sqlite3.Error) as error:
            if str(error) != last_error:
                last_error = str(error)
                yield {"event": "unavailable", "program": program, "error": last_error}
        else:
            current = {"deployment": profile["deployment"], "verified_source": profile["verified_source"],
                       "interface": {key: value for key, value in profile["interface"].items() if key != "definition"}}
            if current != previous or last_error is not None:
                event = "observed" if previous is None else "changed" if current != previous else "resumed"
                yield {"event": event, "program": program, "context_slot": profile["context_slot"], **current}
            previous, last_error = current, None
        sleep(interval)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program")
    parser.add_argument("--watch", nargs="?", type=int, const=60, metavar="SECONDS",
                        help="Check periodically and emit a JSON line when the observed program changes (default 60 seconds).")
    args = parser.parse_args()
    try:
        if args.watch is None:
            print(json.dumps(inspect_program(args.program, source_lookup=read_build_registry), indent=2, ensure_ascii=True))
        else:
            for event in watch_program(args.program, args.watch):
                print(json.dumps(event, ensure_ascii=True), flush=True)
    except KeyboardInterrupt:
        pass
    except (LookupError, ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")
