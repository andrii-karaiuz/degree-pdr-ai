"""Issue strong pilot credentials on an explicitly authorized Azure replica."""

import argparse
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

import psycopg
from psycopg.rows import dict_row

from issue_study_access import ALIASES, HEADER, ROOT, roster, verify_hashes, write_workbook
from backend.app.password_login_limit import RESET_SQL
from backend.app.study_pilot import set_participant_password


FILENAME = "study_participants_azure_access.xlsx"
PENDING_FILENAME = "study_participants_azure_access.pending-approval.xlsx"
PASSWORD = re.compile(r"(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9_-]{32}\Z")
HOST = re.compile(r"[a-z0-9-]+\.postgres\.database\.azure\.com\Z")


def strong_password():
    while True:
        value = secrets.token_urlsafe(24)
        if PASSWORD.fullmatch(value):
            return value


def read_workbook(path):
    from openpyxl import load_workbook

    with path.open("rb") as handle:
        book = load_workbook(handle, read_only=True)
        try:
            if len(book.worksheets) != 1:
                raise ValueError("Expected one private worksheet")
            header, *rows = book.active.values
        finally:
            book.close()
    if (header != HEADER or len(rows) != len(ALIASES) or any(len(row) != 3 for row in rows)
            or tuple(row[1] for row in rows) != ALIASES):
        raise ValueError("Unexpected private workbook structure")
    passwords = [row[2] for row in rows]
    if any(not isinstance(p, str) or not PASSWORD.fullmatch(p) for p in passwords) or len(set(passwords)) != len(rows):
        raise ValueError("Invalid or repeated password in the private workbook")
    return rows


def stage_file(path, conn, provided_names=None):
    people = conn.execute("""SELECT p.alias,p.admission,a.first_name
        FROM study_pilot_participant p JOIN learner_account a ON a.id=p.account_id
        WHERE a.is_test AND a.role='learner' AND a.deleted_at IS NULL AND a.login=p.alias
        ORDER BY substring(p.alias FROM 5)::int""").fetchall()
    if (tuple(row["alias"] for row in people) != ALIASES
            or [row["admission"] for row in people] != ["active"] * 15 + ["reserve"] * 3):
        raise ValueError("Unexpected pilot roster for the private workbook")
    names = tuple(row["first_name"].strip() for row in people)
    if provided_names is not None:
        if len(provided_names) != len(ALIASES):
            raise ValueError("Provide one name for each pilot alias, in order")
        names = tuple(recorded or provided for recorded, provided in zip(names, provided_names, strict=True))
    if not path.exists():
        if not all(names):
            raise ValueError("Names are missing in the account roster. Prepare the workbook with the organizer's list first.")
        used = set()
        while len(used) < len(ALIASES):
            used.add(strong_password())
        write_workbook(path, list(zip(names, ALIASES, used, strict=True)))
    rows = read_workbook(path)
    if any(not isinstance(row[0], str) or not row[0].strip() or (name and row[0] != name)
           for row, name in zip(rows, names, strict=True)):
        raise ValueError("The private workbook names no longer match the pilot roster")
    return rows


def issue(conn, directory):
    final = directory / FILENAME
    legacy_pending = directory / ("." + FILENAME + ".pending")
    pending = legacy_pending if legacy_pending.exists() else directory / PENDING_FILENAME
    conn.execute("SELECT pg_advisory_lock(hashtext('study-pilot-provision'))")
    with conn.transaction():
        people = roster(conn)
        if conn.execute("SELECT count(*) AS n FROM study_pilot_assignment").fetchone()["n"] != 54:
            raise ValueError("Unexpected pilot assignment count")
        if final.exists():
            rows = read_workbook(final)
        else:
            rows = stage_file(pending, conn)
        local_only = [person["local_password_only"] for person in people]
        if all(local_only) and not final.exists():
            for row, person in zip(rows, people, strict=True):
                owner = person["id"]
                set_participant_password(conn, owner, row[2], reissue=True)
                conn.execute(RESET_SQL, (owner,))
                conn.execute("UPDATE study_pilot_participant SET local_password_only=false WHERE account_id=%s", (owner,))
        elif any(local_only):
            raise ValueError("The restored cohort has inconsistent public login state")
        verify_hashes(rows, roster(conn))
    if not final.exists():
        # The verified stage can be published on a retry if Excel holds a file open.
        pending.replace(final)
    return final


def private_directory(directory):
    directory = directory.resolve()
    if directory.is_relative_to(ROOT):
        raise ValueError("Save the workbook outside the Git checkout")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "nt":
        identity = subprocess.check_output(["whoami.exe", "/user", "/fo", "csv", "/nh"], text=True)
        sid = re.search(r"S-1-\d+(?:-\d+)+", identity).group()
        check = subprocess.run(["icacls.exe", str(directory), "/inheritance:r", "/grant:r",
                                f"*{sid}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"], capture_output=True)
        if check.returncode:
            raise ValueError("Cannot secure the workbook directory")
        remove_extra = subprocess.run(["icacls.exe", str(directory), "/remove:g",
                                       "*S-1-5-32-544", "*S-1-3-4"], capture_output=True)
        if remove_extra.returncode:
            raise ValueError("Cannot restrict workbook directory access")
    else:
        directory.chmod(0o700)
    return directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", help="Name from a private PostgreSQL service file")
    parser.add_argument("--host", help="Exact approved Azure PostgreSQL hostname")
    parser.add_argument("--directory", type=Path, required=True, help="Dedicated private output folder")
    parser.add_argument("--names-stdin", action="store_true", help="Read the organizer's names for missing account names as 18 UTF-8 lines")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare-only", action="store_true", help="Stage a workbook using the local roster without changing credentials")
    mode.add_argument("--apply", action="store_true", help="Use only after explicit approval of password rotation")
    arguments = parser.parse_args()
    if arguments.prepare_only:
        if arguments.host or arguments.service:
            parser.error("Workbook preparation reads only the project's local PostgreSQL roster")
        from local_postgres import ProjectPostgres

        directory = private_directory(arguments.directory)
        destination = directory / PENDING_FILENAME
        if (directory / FILENAME).exists() or (directory / ("." + FILENAME + ".pending")).exists():
            raise ValueError("A separate credential issuance already exists in this directory")
        names = None
        if arguments.names_stdin:
            lines = sys.stdin.buffer.read().decode("utf-8-sig").splitlines()
            names = tuple(line.strip() for line in lines)
        with ProjectPostgres().connect() as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            stage_file(destination, conn, names)
        print(f"Staged workbook verified for 18 participants. Credentials are not active: {destination}")
        return
    if arguments.names_stdin or not HOST.fullmatch(arguments.host or "") or not re.fullmatch(r"[A-Za-z0-9_-]+", arguments.service or ""):
        parser.error("Explicit rotation approval, an Azure host, and a valid service name are required")
    directory = private_directory(arguments.directory)
    with psycopg.connect(service=arguments.service, host=arguments.host, dbname="degree_pdr_ai",
                         sslmode="verify-full", autocommit=True, row_factory=dict_row) as conn:
        destination = issue(conn, directory)
    print(f"Verified 18 installed credentials. Private workbook: {destination}")


if __name__ == "__main__":
    main()
