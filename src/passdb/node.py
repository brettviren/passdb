import subprocess
from typing import Dict, List, Optional, Any, Iterator
from functools import lru_cache

# --- Pass Interaction Helpers ---

def _run_pass_command(args: List[str]) -> Optional[str]:
    """Runs a pass command and returns stdout if successful (RC=0), None otherwise."""
    cmd = ["pass"] + args
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            encoding='utf-8'
        )
        if result.returncode == 0:
            return result.stdout
        return None
    except FileNotFoundError:
        # If 'pass' isn't found, we treat this as a failure to interact.
        return None

@lru_cache(maxsize=None)
def _list_children(path: str) -> List[str]:
    """Lists immediate children names (entries or directories) under path."""
    
    # Use 'pass ls' which lists all entries recursively under the path.
    output = _run_pass_command(["ls", path])
    if output is None:
        return []

    children = set()
    
    path_prefix = path.rstrip('/') + '/' if path else ""

    for line in output.splitlines():
        if not line.startswith(path_prefix):
            continue
            
        relative_path = line[len(path_prefix):]
        
        if not relative_path:
            continue

        # Find the first path separator
        parts = relative_path.split('/', 1)
        child_name = parts[0]
        
        # If the child name ends in .gpg, strip it to get the entry name.
        if child_name.endswith(".gpg"):
            child_name = child_name[:-4]
        
        children.add(child_name)
        
    return sorted(list(children))

@lru_cache(maxsize=None)
def _fetch_content(path: str) -> Optional[str]:
    """Fetches the content of a specific pass entry."""
    return _run_pass_command(["show", path])

# --- Content Parsing Logic ---

@lru_cache(maxsize=None)
def _parse_content(content: str) -> tuple[Optional[str], Dict[str, str], List[str]]:
    """Parses raw pass entry content into secret, data dict, and text list."""
    lines = content.splitlines()
    if not lines:
        return None, {}, []

    _secret = lines[0]
    data: Dict[str, str] = {}
    _text: List[str] = []
    
    current_key: Optional[str] = None
    current_value_lines: List[str] = []

    def finalize_key_value():
        nonlocal current_key, current_value_lines
        if current_key is not None:
            # The first line of the value (current_value_lines[0]) is already stripped.
            value = current_value_lines[0]
            if len(current_value_lines) > 1:
                # Continuation lines need lstrip() and are joined by newlines
                value += "\n" + "\n".join(line.lstrip() for line in current_value_lines[1:])
            
            data[current_key] = value
        current_key = None
        current_value_lines = []

    for line in lines[1:]:
        if not line.strip():
            continue

        if line.startswith((' ', '\t')):
            # Continuation line (Type 2)
            if current_key is not None:
                current_value_lines.append(line)
            else:
                # Continuation outside of a key/value pair context. Treat as text continuation.
                _text.append(line.lstrip())
                
        elif ':' in line:
            # Key/Value start line (Type 1: No leading whitespace, contains colon)
            finalize_key_value()
            
            parts = line.split(':', 1)
            key = parts[0].strip()
            value = parts[1].strip()
            
            current_key = key
            current_value_lines = [value]
            
        else:
            # Text line (Type 3: No leading whitespace, no colon)
            finalize_key_value()
            _text.append(line)

    finalize_key_value()
    
    return _secret, data, _text


# --- Node Class ---

class Node:
    """
    Represents a node in the pass password store tree, which can be a directory, 
    an entry, or both. Implements lazy loading for children and content.
    """
    
    def __init__(self, path: str = ""):
        """
        Constructs a Node instance representing a pass entry path.
        If path is empty, it represents the root of the pass entry tree.
        """
        self.path = path
        
        # Internal state for lazy loading
        self._children: Optional[Dict[str, 'Node']] = None
        self._content_loaded: bool = False
        
        # Content attributes (_secret, _data, _text) are not initialized here.
        # They are set by _load_content() and accessed via __getattr__ or __getitem__.

    def _load_content(self):
        """Fetches and parses entry content if available."""
        if self._content_loaded:
            return
        
        content = _fetch_content(self.path)
        
        if content is not None:
            _secret, _data, _text = _parse_content(content)
            
            # Set attributes directly on the instance dictionary
            self.__dict__['_secret'] = _secret
            self.__dict__['_data'] = _data
            self.__dict__['_text'] = _text
        else:
            # Ensure attributes exist even if content is None (e.g., it's just a directory)
            self.__dict__['_secret'] = None
            self.__dict__['_data'] = {}
            self.__dict__['_text'] = []
        
        self._content_loaded = True

    def _load_children(self):
        """Discovers and initializes child nodes."""
        if self._children is not None:
            return
        
        self._children = {}
        
        child_names = _list_children(self.path)
        
        for name in child_names:
            child_path = f"{self.path}/{name}" if self.path else name
            self._children[name] = Node(child_path)

    # --- Attribute Access for Children and Content ---
    
    def __getattr__(self, name: str) -> Any:
        """Access child nodes or internal content attributes via attribute lookup."""
        
        # 1. Check for internal content attributes (_secret, _data, _text)
        if name in ('_secret', '_data', '_text'):
            self._load_content()
            # Retrieve the value from __dict__ now that it's guaranteed to be set.
            return self.__dict__[name]
            
        # 2. Check for children
        self._load_children()
        if self._children and name in self._children:
            return self._children[name]
        
        # 3. Default behavior
        raise AttributeError(f"'{self.__class__.__name__}' object has no attribute '{name}'")

    # --- Dictionary Interface for Key/Value Pairs and Children ---
    
    def __getitem__(self, key: str) -> Any:
        """Access key/value pairs via dictionary lookup, or child nodes."""
        
        # 1. Check data keys (requires content loading)
        self._load_content()
        if key in self.__dict__['_data']:
            return self.__dict__['_data'][key]
        
        # 2. Check child nodes (requires children loading)
        self._load_children()
        if self._children and key in self._children:
            return self._children[key]
        
        raise KeyError(key)

    def __contains__(self, key: str) -> bool:
        """Check if key exists either as data key or child node name."""
        self._load_content()
        if key in self.__dict__['_data']:
            return True
        
        self._load_children()
        if self._children and key in self._children:
            return True
            
        return False

    def __iter__(self) -> Iterator[str]:
        """Iterate over data keys and child node names."""
        self._load_content()
        keys = set(self.__dict__['_data'].keys())
        
        self._load_children()
        if self._children:
            keys.update(self._children.keys())
            
        yield from sorted(list(keys))

    def __len__(self) -> int:
        """Return the total number of data keys and child nodes."""
        self._load_content()
        count = len(self.__dict__['_data'])
        
        self._load_children()
        if self._children:
            count += len(self._children)
        return count

    # --- Representation ---
    
    def __repr__(self) -> str:
        return f"<Node path='{self.path}'>"
