import pytest
from unittest.mock import patch, MagicMock
from passdb import PassDB  # Assuming your script is named passdb.py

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
    from passdb import cli
    from click.testing import CliRunner
    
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
    
    from passdb import cli
    from click.testing import CliRunner
    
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
