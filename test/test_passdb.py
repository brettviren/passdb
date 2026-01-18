import pytest
from unittest.mock import patch, MagicMock
from passdb import PassDB  # Assuming your script is named passdb.py
from passdb import cli
from click.testing import CliRunner

# --- Fixtures ---

@pytest.fixture
def mock_pass_show():
    """Mocks the subprocess call to 'pass show'."""
    with patch("subprocess.run") as mock_run:
        yield mock_run

# --- Parser & Multi-line Tests ---

def test_parse_standard_entry(mock_pass_show):
    content = "mysecret123\nkey1: value1\nkey2: value2"
    mock_pass_show.return_value = MagicMock(returncode=0, stdout=content)
    
    db = PassDB("test-entry")
    assert db.data["_secret"] == "mysecret123"
    assert db.data["key1"] == "value1"
    assert db.data["key2"] == "value2"

def test_parse_multiline_continuation(mock_pass_show):
    content = (
        "secret\n"
        "description: This is a\n"
        "  long value that spans\n"
        "  multiple lines.\n"
        "author: brett"
    )
    mock_pass_show.return_value = MagicMock(returncode=0, stdout=content)
    
    db = PassDB("test-entry")
    expected_desc = "This is a\nlong value that spans\nmultiple lines."
    assert db.data["description"] == expected_desc
    assert db.data["author"] == "brett"

def test_parse_invalid_format(mock_pass_show):
    # Line 2 is not a key:value and not indented
    content = "secret\ninvalid line here"
    mock_pass_show.return_value = MagicMock(returncode=0, stdout=content)
    
    with pytest.raises(ValueError, match="Does not follow 'key: value'"):
        PassDB("test-entry")

# --- Interpolation Tests ---

def test_recursive_interpolation(mock_pass_show):
    content = (
        "secret\n"
        "resource: server01\n"
        "domain: example.com\n"
        "endpoint: https://{resource}.{domain}/api"
    )
    mock_pass_show.return_value = MagicMock(returncode=0, stdout=content)
    
    db = PassDB("test-entry")
    assert db.resolved_data["endpoint"] == "https://server01.example.com/api"

def test_circular_dependency(mock_pass_show):
    content = (
        "secret\n"
        "key_a: refers to {key_b}\n"
        "key_b: refers to {key_a}"
    )
    mock_pass_show.return_value = MagicMock(returncode=0, stdout=content)
    
    with pytest.raises(RecursionError, match="Circular reference"):
        PassDB("test-entry")

# --- Shell Export Tests ---

def test_shell_output_sanitization(mock_pass_show, capsys):
    
    content = "secret\nexec aider: run-command\napi key: 12345"
    mock_pass_show.return_value = MagicMock(returncode=0, stdout=content)
    
    runner = CliRunner()
    # Test Fish output
    result = runner.invoke(cli, ["shell", "-s", "fish", "test-entry"])
    assert result.exit_code == 0
    assert "set -gx exec_aider 'run-command';" in result.output
    assert "set -gx api_key '12345';" in result.output

# --- Exec Command Tests ---

def test_exec_command_invocation(mock_pass_show):
    content = (
        "secret\n"
        "model: o1-preview\n"
        "exec aider: aider --model {model}"
    )
    mock_pass_show.return_value = MagicMock(returncode=0, stdout=content)
    
    with patch("subprocess.run") as mock_exec:
        # Mocking the first call (pass show) and second call (the actual exec)
        mock_exec.side_effect = [
            MagicMock(returncode=0, stdout=content), # For PassDB init
            MagicMock(returncode=0)                   # For the actual execution
        ]
        
        runner = CliRunner()
        result = runner.invoke(cli, ["exec", "aider", "test-entry"])
        
        assert result.exit_code == 0
        # Verify that the command was interpolated before execution
        mock_exec.assert_called_with("aider --model o1-preview", shell=True, check=True)

# --- Audit Command Tests ---

def test_audit_with_search_string():
    runner = CliRunner()
    
    # Mock subprocess.run for both 'pass git ls-files' and subsequent 'pass show' calls
    with patch("subprocess.run") as mock_run:
        
        # Setup side effect for subprocess.run calls:
        # 1. pass git ls-files -> returns list of entries (including non-matching ones)
        # 2. pass show web/google -> returns valid content
        # 3. pass show web/amazon -> returns invalid content (to trigger error)
        
        mock_run.side_effect = [
            # 1. pass git ls-files (Returns all files)
            MagicMock(returncode=0, stdout="web/google.gpg\nweb/amazon.gpg\nother/entry.gpg\n"),
            
            # 2. pass show web/google (Success)
            MagicMock(returncode=0, stdout="secret_google\nuser: user@google.com"),
            
            # 3. pass show web/amazon (Failure - invalid format)
            MagicMock(returncode=0, stdout="secret_amazon\nkey: value\ninvalid line"),
        ]
        
        # We search for "web/"
        result = runner.invoke(cli, ["audit", "web/"])
        
        assert result.exit_code == 0
        
        # Check that 'pass git ls-files' was called without arguments
        mock_run.call_args_list[0].assert_called_with(
            ['pass', 'git', 'ls-files'], capture_output=True, text=True
        )
        
        # Check that 'pass show' was called only for entries matching "web/"
        # Call 1: pass git ls-files
        # Call 2: pass show web/google
        # Call 3: pass show web/amazon
        assert mock_run.call_args_list[1].args[0] == ['pass', 'show', 'web/google']
        assert mock_run.call_args_list[2].args[0] == ['pass', 'show', 'web/amazon']
        assert len(mock_run.call_args_list) == 3
        
        # Check output summary
        assert "Scanned: 2, Errors: 1" in result.output
        assert "[FAIL] web/amazon:" in result.output
        
        
def test_audit_no_search_string():
    runner = CliRunner()
    
    with patch("subprocess.run") as mock_run:
        
        # 1. pass git ls-files -> returns list of all entries
        # 2. pass show entry1 -> success
        # 3. pass show entry2 -> success
        
        mock_run.side_effect = [
            # 1. pass git ls-files
            MagicMock(returncode=0, stdout="entry1.gpg\nentry2.gpg\n"),
            
            # 2. pass show entry1 (Success)
            MagicMock(returncode=0, stdout="secret1\nkey: value1"),
            
            # 3. pass show entry2 (Success)
            MagicMock(returncode=0, stdout="secret2\nkey: value2"),
        ]
        
        result = runner.invoke(cli, ["audit"])
        
        assert result.exit_code == 0
        
        # Check that 'pass git ls-files' was called
        mock_run.call_args_list[0].assert_called_with(
            ['pass', 'git', 'ls-files'], capture_output=True, text=True
        )
        
        # Check output summary
        assert "Scanned: 2, Errors: 0" in result.output
