import os
import re
from pathlib import Path
import lancedb
from fastembed import TextEmbedding
import numpy as np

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
    if len(text) >= 50:
        # Construct context-aware header
        context_parts = []
        if h1: context_parts.append(h1)
        if h2: context_parts.append(h2)
        if h3: context_parts.append(h3)
        context_header = " > ".join(context_parts)
        
        chunks.append({
            "text": f"Context: {context_header}\n\n{text}",
            "path": str(relative_path),
            "url": url
        })

if __name__ == "__main__":
    main()
