#!/usr/bin/env -S uv run --script
# -*- python -*-
# /// script
# dependencies = ["click>=8.4.2"]
# ///

import os
import subprocess
import sys
import re
import click
from pathlib import Path

try:
    from passdb.completions import add_completions
except ImportError:  # run directly as a script
    from completions import add_completions

class PassDB:
    def __init__(self, name):
        self.name = name
        self.raw_content = self._fetch_pass_entry(name)
        self.data = self._parse(self.raw_content)
        self.resolved_data = self._resolve_all(self.data)

    def _fetch_pass_entry(self, name):
        """Fetch content from the pass utility."""
        cmd = ["pass", "show", name]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise click.ClickException(f"Pass entry '{name}' not found.")
        return result.stdout

    def _parse(self, content):
        """State machine to parse keys, values, and multi-line continuations."""
        lines = content.splitlines()
        if not lines:
            return {}

        # First line is always the primary secret
        data = {"_secret": lines[0]}
        last_key = None

        for i, line in enumerate(lines[1:], start=2):
            if not line.strip():
                continue

            # Continuation line (starts with whitespace)
            if line.startswith((" ", "\t")):
                if last_key:
                    data[last_key] += "\n" + line.strip()
                else:
                    raise ValueError(f"Line {i}: Continuation found without leading key.")
            # Key-Value line
            elif ":" in line:
                key, value = line.split(":", 1)
                last_key = key.strip()
                data[last_key] = value.strip()
            else:
                raise ValueError(f"Line {i}: Does not follow 'key: value' or continuation format.")
        
        return data

    def _resolve_all(self, data):
        """Recursive string interpolation for all values."""
        resolved = {}
        # Simple iterative resolution to handle dependencies
        # We use a copy to avoid mutating during iteration
        for k in data:
            resolved[k] = self._interpolate(k, data)
        return resolved

    def _interpolate(self, key, data, visited=None):
        if visited is None:
            visited = set()
        
        if key in visited:
            raise RecursionError(f"Circular reference detected in key: {key}")
        
        visited.add(key)
        value = data[key]
        
        # Find all {tags}
        tags = re.findall(r"\{(.*?)\}", value)
        for tag in tags:
            if tag in data:
                # Recursively resolve the tag
                tag_value = self._interpolate(tag, data, visited)
                value = value.replace(f"{{{tag}}}", tag_value)
        
        return value

cmddef = dict(context_settings = dict(auto_envvar_prefix='PASSDB',
                                      show_default=True,
                                      help_option_names=['-h', '--help']))
@click.group(**cmddef)
def cli():
    """
    passdb: A database and execution wrapper for ZX2C4 pass.

    The first line of any entry in your password store is still interpreted as a secret.

    Every subsequent line is interpreted either as a key/value pair or text.

    A key/value pair are separated by an initial colon (":").  Keys may have
    spaces.  Values may be have multiple lines when separated by a newline
    followed by whitespace.  Any line that lacks a colon and whitespace prefix
    is considered part of a text block.
    """
    pass

add_completions(cli, "passdb")

MAX_ENTRIES = 200               # to offer in one shell completion

def complete_entry(ctx, param, incomplete):
    """Entry names, from the file names in the store.  Nothing is decrypted."""
    try:
        head, _, tail = incomplete.rpartition("/")
        if incomplete.startswith("/") or ".." in head.split("/"):
            return []           # outside of the store
        store = os.environ.get("PASSWORD_STORE_DIR") or Path.home() / ".password-store"
        top = os.path.join(store, head)
        found = []
        for where, dirs, files in os.walk(top):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                             and (where != top or d.startswith(tail)))
            for name in sorted(files):
                entry = os.path.relpath(os.path.join(where, name), store)
                if not entry.endswith(".gpg") or re.search(r"[\s,]", entry):
                    continue    # click's shell code would split the name
                if entry[:-4].startswith(incomplete):
                    found.append(entry[:-4])
            if len(found) >= MAX_ENTRIES:
                break
        return found[:MAX_ENTRIES]
    except Exception:  # a traceback would garble the command line being typed
        return []

@cli.command()
@click.argument("key_name")
@click.argument("entry_name", shell_complete=complete_entry)
def key(key_name, entry_name):
    """
    Return the value for KEY_NAME in entry ENTRY_NAME.
    """
    db = PassDB(entry_name)
    if key_name in db.resolved_data:
        click.echo(db.resolved_data[key_name])
    else:
        click.echo(f"Key '{key_name}' not found in '{entry_name}'.", err=True)
        sys.exit(1)

@cli.command()
@click.option("-s", "--shell-type", default="auto",
              help="Shell syntax to emit, auto looks for a SHELL env var", 
              type=click.Choice(["auto", "bash", "fish"]))
@click.option("-k", "--key", "target_keys",
              help="Specific key to export.", multiple=True,)
@click.option("-p", "--prefix", default="",
              help="Prefix for variable names.")
@click.argument("entry_name", shell_complete=complete_entry)
def shell(shell_type, target_keys, prefix, entry_name):
    """
    Emit shell environment variable settings.

    Shell environment variables are defined by line written as:

        env VARIABLE: VALUE
    
    If one or more -k/--key options are given then only those specific "env"
    variables are emitted.  Otherwise, all are.

    Any space or other character not valid in an environment variable is
    converted to underscore ("_").
    """
    db = PassDB(entry_name)
    if target_keys:
        items = {f'env {key}': db.resolved_data[f'env {key}'] for key in target_keys}
    else:
        items = db.resolved_data
    
    if shell_type == "auto":
        shell_type = os.environ.get("SHELL", "bash")
        shell_type = shell_type.split("/")[-1]

    for k, v in items.items():
        if not k.startswith("env "):
            continue
        k = k[4:]

        # Sanitize key name: spaces to underscores, remove non-alphanumeric
        var_name = f"{prefix}{re.sub(r'[^a-zA-Z0-9_]', '_', k)}"
        if shell_type == "fish":
            click.echo(f"set -gx {var_name} '{v}';")
        else:
            click.echo(f"export {var_name}='{v}';")

@cli.command()
@click.argument("subcommand")
@click.argument("entry_name", shell_complete=complete_entry)
def exec(subcommand, entry_name):
    """Execute a command defined in the 'exec SUBCOMMAND' key."""
    db = PassDB(entry_name)
    exec_key = f"exec {subcommand}"
    
    if exec_key not in db.resolved_data:
        click.echo(f"No '{exec_key}' found in '{entry_name}'.", err=True)
        sys.exit(1)
    
    cmd = db.resolved_data[exec_key]
    # Execute using the user's shell
    subprocess.run(cmd, shell=True, check=True)

@cli.command()
@click.argument("search_string", required=False, shell_complete=complete_entry)
def audit(search_string=None):
    """Audit the entire password store (or entries matching SEARCH_STRING) for formatting errors."""
    
    # Use 'pass git ls-files' to get the list of entries, which returns paths ending in .gpg.
    cmd = ["pass", "git", "ls-files"]
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    
    if result.returncode != 0:
        click.echo(f"Error running 'pass git ls-files': {result.stderr}", err=True)
        sys.exit(1)
        
    all_gpg_files = result.stdout.splitlines()
    
    entries = []
    for path in all_gpg_files:
        if path.endswith(".gpg"):
            entry_name = path[:-4] # Remove .gpg extension
            
            # Apply search filter if provided
            if search_string is None or search_string in entry_name:
                entries.append(entry_name)

    count = 0
    errors = 0
    
    for entry_name in entries:
        count += 1
        try:
            # Attempt to initialize PassDB, which fetches and parses the entry
            PassDB(entry_name)
        except Exception as e:
            click.echo(f"[FAIL] {entry_name}: {e}", err=True)
            errors += 1
            
    click.echo(f"\nAudit complete. Scanned: {count}, Errors: {errors}")

if __name__ == "__main__":
    cli()
