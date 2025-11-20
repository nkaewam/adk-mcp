import os
import re
from pathlib import Path
import lancedb
from fastembed import TextEmbedding
import numpy as np
import textwrap

def main():
    # Path to the docs directory (assumed to be in the root of the project)
    # Since builder.py is in src/adk_mcp/, we go up 3 levels to find adk-docs
    project_root = Path(__file__).parent.parent.parent
    docs_dir = project_root / "adk-docs" / "docs"
    
    if not docs_dir.exists():
        print(f"Error: Docs directory not found at {docs_dir}")
        return

    data_dir = Path(__file__).parent / "data"
    data_dir.mkdir(exist_ok=True)
    db_path = data_dir / "adk.lance"
    
    print(f"Connecting to LanceDB at {db_path}")
    db = lancedb.connect(db_path)
    
    print("Loading embedding model...")
    # This will download the model if not present
    embedding_model = TextEmbedding("BAAI/bge-small-en-v1.5")
    
    all_chunks = []
    
    print(f"Scanning {docs_dir} for Markdown files...")
    for md_file in docs_dir.glob("**/*.md"):
        if md_file.is_file():
            with open(md_file, 'r', encoding='utf-8') as f:
                content = f.read()

            # Resolve snippets
            # project_root is the root of the repo (containing adk-docs)
            # snippets are relative to adk-docs root
            content = _resolve_snippets(content, project_root / "adk-docs")
            
            relative_path = md_file.relative_to(docs_dir)
            
            # Base URL for ADK docs
            base_url = "https://google.github.io/adk-docs"
            
            # Construct URL by removing .md extension
            url_path = relative_path.with_suffix('')
            # If it's index.md, the URL is usually the parent directory
            if url_path.name == 'index':
                url_path = url_path.parent
            
            url = f"{base_url}/{url_path}"
            
            # Improved chunking by H2 and H3
            chunks = []
            current_h1 = ""
            current_h2 = ""
            current_h3 = ""
            current_content = []
            
            lines = content.split('\n')
            for line in lines:
                if line.startswith('# '):
                    # Save previous chunk before new H1
                    if current_content:
                        _save_chunk(chunks, current_h1, current_h2, current_h3, current_content, relative_path, url)
                    current_h1 = line[2:].strip()
                    current_h2 = ""
                    current_h3 = ""
                    current_content = [line]
                elif line.startswith('## '):
                    # Save previous chunk before new H2
                    if current_content:
                        _save_chunk(chunks, current_h1, current_h2, current_h3, current_content, relative_path, url)
                    current_h2 = line[3:].strip()
                    current_h3 = ""
                    current_content = [line]
                elif line.startswith('### '):
                    # Save previous chunk before new H3
                    if current_content:
                        _save_chunk(chunks, current_h1, current_h2, current_h3, current_content, relative_path, url)
                    current_h3 = line[4:].strip()
                    current_content = [line]
                else:
                    current_content.append(line)
            
            # Last chunk
            if current_content:
                _save_chunk(chunks, current_h1, current_h2, current_h3, current_content, relative_path, url)
            
            all_chunks.extend(chunks)
    
    print(f"Found {len(all_chunks)} chunks.")
    
    if not all_chunks:
        print("No chunks found. Exiting.")
        return
    
    # Embed and store
    print("Embedding chunks...")
    texts = [c['text'] for c in all_chunks]
    embeddings = list(embedding_model.embed(texts))
    
    for i, chunk in enumerate(all_chunks):
        chunk['vector'] = embeddings[i]
    
    # Create table
    table_name = "adk_docs"
    if table_name in db.table_names():
        print(f"Dropping existing table {table_name}")
        db.drop_table(table_name)
    
    print(f"Creating table {table_name}...")
    db.create_table(table_name, data=all_chunks)
    print(f"Successfully created table {table_name} with {len(all_chunks)} rows.")

def _save_chunk(chunks, h1, h2, h3, content_lines, relative_path, url):
    text = '\n'.join(content_lines).strip()
    if len(text) < 50:
        return

    # Check for language tabs
    # Pattern: === "Language" followed by indented block
    if '=== "' in text:
        # This chunk contains tabs, we need to split it
        _process_language_tabs(chunks, h1, h2, h3, text, relative_path, url)
    else:
        # No tabs, mark as 'all'
        _add_chunk(chunks, h1, h2, h3, text, relative_path, url, "all")

def _process_language_tabs(chunks, h1, h2, h3, text, relative_path, url):
    lines = text.split('\n')
    common_content = []
    language_contents = {} # language -> list of lines
    current_language: str | None = None
    
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith('=== "'):
            # Found a language tab
            match = re.match(r'^\s*=== "([^"]+)"', line)
            if match:
                current_language = match.group(1).lower()
                if current_language not in language_contents:
                    language_contents[current_language] = []
                i += 1
                continue
        
        if current_language:
            # Check if line is indented (part of the tab) or empty
            if line.strip() == "" or line.startswith('    ') or line.startswith('\t'):
                # Remove 4 spaces of indentation if present
                content_line = line[4:] if line.startswith('    ') else (line[1:] if line.startswith('\t') else line)
                language_contents[current_language].append(content_line)
            else:
                # Not indented, back to common content or new tab
                current_language = None
                common_content.append(line)
        else:
            common_content.append(line)
        i += 1

    common_text = '\n'.join(common_content).strip()
    
    if not language_contents:
        # Fallback if parsing failed to find actual tabs
        _add_chunk(chunks, h1, h2, h3, text, relative_path, url, "all")
        return

    for lang, lang_lines in language_contents.items():
        lang_text = '\n'.join(lang_lines).strip()
        combined_text = f"{common_text}\n\n{lang_text}".strip()
        if len(combined_text) >= 50:
            _add_chunk(chunks, h1, h2, h3, combined_text, relative_path, url, lang)

def _add_chunk(chunks, h1, h2, h3, text, relative_path, url, language):
    # Construct context-aware header
    context_parts = []
    if h1: context_parts.append(h1)
    if h2: context_parts.append(h2)
    if h3: context_parts.append(h3)
    context_header = " > ".join(context_parts)
    
    chunks.append({
        "text": f"Context: {context_header}\n\n{text}",
        "path": str(relative_path),
        "url": url,
        "language": language
    })

def _resolve_snippets(content: str, project_root: Path) -> str:
    # Regex to find snippet inclusions
    # Matches: indentation, --8<--, "path/to/file[:section]"
    snippet_pattern = re.compile(r'^(\s*)--8<--\s*"([^"]+)"\s*$', re.MULTILINE)
    
    def replace_snippet(match):
        indentation = match.group(1)
        snippet_ref = match.group(2)
        
        # Parse path and section
        if ':' in snippet_ref:
            parts = snippet_ref.split(':')
            file_path_str = parts[0]
            section = parts[1] if len(parts) > 1 else None
        else:
            file_path_str = snippet_ref
            section = None
            
        # Resolve file path
        file_path = project_root / file_path_str
        
        if not file_path.exists():
            print(f"Warning: Snippet file not found: {file_path}")
            return match.group(0)
            
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                file_content = f.read()
        except Exception as e:
            print(f"Error reading snippet {file_path}: {e}")
            return match.group(0)
            
        if section:
            # Extract section
            start_marker = f"--8<-- [start:{section}]"
            end_marker = f"--8<-- [end:{section}]"
            
            start_idx = -1
            end_idx = -1
            
            lines = file_content.splitlines()
            for i, line in enumerate(lines):
                if start_marker in line:
                    start_idx = i
                elif end_marker in line:
                    end_idx = i
                    break
            
            if start_idx != -1 and end_idx != -1:
                snippet_lines = lines[start_idx+1 : end_idx]
                full_snippet = '\n'.join(snippet_lines)
                file_content = textwrap.dedent(full_snippet)
            else:
                print(f"Warning: Section {section} not found in {file_path}")
                return match.group(0)

        # Apply indentation
        if indentation:
            lines = file_content.splitlines()
            indented_lines = [indentation + line for line in lines]
            return '\n'.join(indented_lines)
        else:
            return file_content

    return snippet_pattern.sub(replace_snippet, content)

if __name__ == "__main__":
    main()
