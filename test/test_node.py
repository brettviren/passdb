import pytest
import subprocess
from typing import List, Dict, Any
from passdb.node import Node, _list_children, _fetch_content, _parse_content

# --- Mock Data ---

# MOCK_PASS_STORE defines the expected outputs for 'pass ls' and 'pass show' commands.
MOCK_PASS_STORE = {
    # 'ls' keys are paths passed to 'pass ls'. Values are recursive lists of entries/dirs found.
    "ls": {
        "": [
            "root_entry.gpg",
            "com/google/gemini.gpg",
            "com/github/repo.gpg",
            "net/example/server.gpg",
            "com/subdir/", 
            "com/subdir.gpg",
        ],
        "com": [
            "com/google/gemini.gpg",
            "com/github/repo.gpg",
            "com/subdir/",
            "com/subdir.gpg",
        ],
        "com/google": [
            "com/google/gemini.gpg",
        ],
        "com/subdir": [
            "com/subdir.gpg",
        ],
        "net/example": [
            "net/example/server.gpg",
        ]
    },
    # 'show' keys are paths passed to 'pass show'. Values are the decrypted content.
    "show": {
        "root_entry": "root_secret_password\nurl: https://root.com\nuser: root_user",
        "com/google/gemini": "AI_password\nusername: gemini_user\nnotes: This is a note\n  that continues on the next line.\n\n  And another paragraph.\n\nkey with spaces: value with spaces",
        "com/github/repo": "github_token\n", # Minimal entry
        "net/example/server": "server_pass\nkey1: value1\nkey2: value2\ntext line 1\ntext line 2",
        "com/subdir": "subdir_pass\nkey: value",
    }
}

# --- Fixtures ---

class MockSubprocessResult:
    """Mimics the result object returned by subprocess.run."""
    def __init__(self, stdout: str, returncode: int = 0):
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = ""

@pytest.fixture
def mock_pass_commands(monkeypatch):
    """Fixture to mock subprocess.run for 'pass' commands."""

    def fake_subprocess_run(cmd: List[str], **kwargs) -> MockSubprocessResult:
        if cmd[0] != "pass":
            raise RuntimeError("Attempted to run non-pass command")

        command = cmd[1]
        path = cmd[2] if len(cmd) > 2 else ""

        if command == "ls":
            # pass ls output lists entries recursively relative to the store root
            if path in MOCK_PASS_STORE["ls"]:
                output_lines = MOCK_PASS_STORE["ls"][path]
                return MockSubprocessResult("\n".join(output_lines))
            
            # If path is not found or is a leaf entry, pass ls returns nothing (RC=0)
            return MockSubprocessResult("")

        elif command == "show":
            if path in MOCK_PASS_STORE["show"]:
                return MockSubprocessResult(MOCK_PASS_STORE["show"][path])
            
            # If entry doesn't exist, 'pass show' usually returns RC != 0
            return MockSubprocessResult(f"Error: Entry {path} not found.", returncode=1)
        
        return MockSubprocessResult("", returncode=1)

    # Patch subprocess.run globally for the duration of the tests
    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    
    # Clear caches for functions relying on _run_pass_command to ensure isolation
    _list_children.cache_clear()
    _fetch_content.cache_clear()
    _parse_content.cache_clear()


# --- Test Cases for Parsing Logic (Internal functions) ---

def test_parse_standard_entry():
    content = "secret\nuser: alice\nurl: http://example.com"
    secret, data, text = _parse_content(content)
    assert secret == "secret"
    assert data == {"user": "alice", "url": "http://example.com"}
    assert text == []

def test_parse_multiline_continuation():
    # Continuation lines start with whitespace and are stripped of leading whitespace
    content = "secret\nkey1: value1\n  continuation line 1\n\tcontinuation line 2\nkey2: value2"
    secret, data, text = _parse_content(content)
    assert secret == "secret"
    assert data["key1"] == "value1\ncontinuation line 1\ncontinuation line 2"
    assert data["key2"] == "value2"
    assert text == []

def test_parse_text_lines():
    # Text lines have no leading whitespace and no colon
    content = "secret\nkey1: value1\n\nThis is a text line.\nAnother text line.\nkey2: value2"
    secret, data, text = _parse_content(content)
    assert secret == "secret"
    assert data == {"key1": "value1", "key2": "value2"}
    assert text == ["This is a text line.", "Another text line."]

def test_parse_mixed_continuation_and_text():
    content = "secret\nkey1: value1\n  continuation of value 1\ntext line 1\n  text continuation\nkey2: value2"
    secret, data, text = _parse_content(content)
    assert secret == "secret"
    assert data == {"key1": "value1\ncontinuation of value 1", "key2": "value2"}
    # Note: Text continuation lines are stripped of leading whitespace
    assert text == ["text line 1", "text continuation"]

def test_parse_empty_content():
    secret, data, text = _parse_content("")
    assert secret is None
    assert data == {}
    assert text == []

def test_parse_only_secret():
    secret, data, text = _parse_content("just the secret")
    assert secret == "just the secret"
    assert data == {}
    assert text == []

# --- Test Cases for Node Class ---

@pytest.mark.usefixtures("mock_pass_commands")
class TestNode:

    def test_root_node_initialization(self):
        root = Node()
        assert root.path == ""
        assert root._children is None
        assert not root._content_loaded
        assert repr(root) == "<Node path=''>"

    def test_specific_node_initialization(self):
        node = Node("com/google/gemini")
        assert node.path == "com/google/gemini"
        assert repr(node) == "<Node path='com/google/gemini'>"

    # --- Children Loading and Access ---

    def test_lazy_loading_children_root(self):
        root = Node()
        
        # Accessing children triggers loading
        assert root.com.path == "com"
        assert root.net.path == "net"
        
        # Check internal state
        assert root._children is not None
        assert sorted(root._children.keys()) == ["com", "net", "root_entry"]

    def test_lazy_loading_children_subdir(self):
        com_node = Node("com")
        
        # Accessing children triggers loading
        assert com_node.google.path == "com/google"
        assert com_node.github.path == "com/github"
        assert com_node.subdir.path == "com/subdir"
        
        assert sorted(com_node._children.keys()) == ["github", "google", "subdir"]

    def test_child_access_via_attribute(self):
        root = Node()
        com_node = root.com
        assert com_node.path == "com"
        
        gemini_node = com_node.google.gemini
        assert gemini_node.path == "com/google/gemini"

    def test_child_access_via_dict(self):
        root = Node()
        com_node = root["com"]
        assert com_node.path == "com"
        
        gemini_node = com_node["google"]["gemini"]
        assert gemini_node.path == "com/google/gemini"

    def test_non_existent_child_raises_attribute_error(self):
        root = Node()
        with pytest.raises(AttributeError):
            _ = root.nonexistent

    def test_non_existent_child_raises_key_error(self):
        root = Node()
        with pytest.raises(KeyError):
            _ = root["nonexistent"]

    # --- Content Loading and Access ---

    def test_lazy_loading_content(self):
        entry = Node("root_entry")
        assert not entry._content_loaded
        
        # Accessing _secret triggers loading
        assert entry._secret == "root_secret_password"
        assert entry._content_loaded

    def test_content_access_internal_attributes(self):
        entry = Node("net/example/server")
        
        # Accessing internal attributes
        assert entry._secret == "server_pass"
        assert entry._text == ["text line 1", "text line 2"]
        
        # _data is accessed via dict interface, but the attribute exists internally
        assert entry._data == {"key1": "value1", "key2": "value2"}

    def test_content_access_via_dict(self):
        entry = Node("net/example/server")
        
        assert entry["key1"] == "value1"
        assert entry["key2"] == "value2"
        
        with pytest.raises(KeyError):
            _ = entry["nonexistent_key"]

    def test_content_multiline_parsing(self):
        entry = Node("com/google/gemini")
        
        assert entry._secret == "AI_password"
        assert entry["username"] == "gemini_user"
        
        expected_notes = "This is a note\nthat continues on the next line.\nAnd another paragraph."
        assert entry["notes"] == expected_notes
        
        assert entry["key with spaces"] == "value with spaces"

    def test_node_that_is_only_a_directory(self):
        # 'com/google' is a directory but not an entry in MOCK_PASS_STORE["show"]
        directory_node = Node("com/google")
        
        # Content access should fail gracefully (return None/empty dict/list)
        assert directory_node._secret is None
        assert directory_node._text == []
        
        # Dict access should only check children, and since 'com/google' is a leaf directory
        # in terms of content, it should raise KeyError for data keys.
        with pytest.raises(KeyError):
            _ = directory_node["some_key"]
            
        # Children access should work (gemini is a child entry)
        assert directory_node.gemini.path == "com/google/gemini"

    # --- Combined Access, Iteration, and Length ---

    def test_contains_check_entry_only(self):
        entry = Node("root_entry")
        assert "url" in entry
        assert "user" in entry
        assert "nonexistent" not in entry
        
    def test_contains_check_directory_only(self):
        com_node = Node("com")
        assert "google" in com_node
        assert "root_entry" not in com_node # root_entry is a sibling, not a child
        assert "url" not in com_node # 'com' is not an entry, so no data keys

    def test_contains_check_mixed_node(self):
        # com/subdir is both an entry (key: value) and a directory (no children in mock setup)
        mixed_node = Node("com/subdir")
        assert "key" in mixed_node
        # If it had a child named 'child', assert 'child' in mixed_node would be True

    def test_iteration(self):
        # Directory node (net/example) -> iterates over children
        directory_node = Node("net/example") 
        assert sorted(list(directory_node)) == ["server"]
        
        # Entry node (net/example/server) -> iterates over data keys
        entry = Node("net/example/server")
        assert sorted(list(entry)) == ["key1", "key2"]
        
        # Root node (mixed children and entries)
        root = Node()
        assert sorted(list(root)) == ["com", "net", "root_entry"]

    def test_length(self):
        root = Node()
        # root has 3 children: com, net, root_entry
        assert len(root) == 3
        
        entry = Node("net/example/server")
        # entry has 2 data keys: key1, key2
        assert len(entry) == 2
        
        directory_node = Node("com/google")
        # directory_node has 1 child: gemini
        assert len(directory_node) == 1
