import os
from pathlib import Path
from mcp.server.fastmcp import FastMCP
import lancedb
from fastembed import TextEmbedding
import numpy as np

# Initialize FastMCP
mcp = FastMCP("ADK Docs")

# Global variables for DB and model to avoid reloading
_db_table = None
_embedding_model = None

def get_db_and_model():
    global _db_table, _embedding_model
    if _db_table is None:
        # Locate data directory relative to this file
        data_dir = Path(__file__).parent / "data"
        db_path = data_dir / "adk.lance"
        
        if not db_path.exists():
            raise FileNotFoundError(
                f"Database not found at {db_path}. "
                "If you are running from source, please run builder.py first. "
                "If installed via package, ensure the data directory was included."
            )
        
        db = lancedb.connect(db_path)
        if "adk_docs" not in db.table_names():
            raise FileNotFoundError(f"Table 'adk_docs' not found in {db_path}.")
        _db_table = db.open_table("adk_docs")
        
    if _embedding_model is None:
        # This will use the cached model or download it if missing
        _embedding_model = TextEmbedding("BAAI/bge-small-en-v1.5")
    
    return _db_table, _embedding_model

@mcp.tool()
def search_adk(query: str, language: str) -> str:
    """Search the Google ADK documentation for relevant information.
    
    Args:
        query: The search query.
        language: The programming language to filter by ("python", "go", "java", or "all").
    """
    try:
        table, model = get_db_and_model()
        
        # Embed query
        query_embedding = list(model.embed([query]))[0]
        
        # Search LanceDB
        # We'll filter by language if it's not "all"
        search_builder = table.search(query_embedding)
        
        if language != "all":
            # Filter for specific language OR general content ('all')
            # LanceDB uses SQL-like filter syntax
            search_builder = search_builder.where(f"language = '{language}' OR language = 'all'", prefilter=True)
        
        results = search_builder.limit(5).to_list()
        
        if not results:
            return f"No relevant results found for language '{language}'."
        
        formatted_results: list[str] = []
        for i, res in enumerate(results, 1):
            source = res.get('url', 'N/A')
            content = res.get('text', 'N/A')
            res_lang = res.get('language', 'N/A')
            
            formatted_results.append(
                f"Result {i} (Language: {res_lang}):\n"
                f"Source: {source}\n"
                f"Content:\n{content}\n"
                f"---"
            )
        
        return "\n\n".join(formatted_results)
    
    except FileNotFoundError as e:
        return f"Error: {str(e)}"
    except Exception as e:
        return f"An error occurred during search: {str(e)}"

def main():
    mcp.run(
        'streamable-http'
    )

if __name__ == "__main__":
    main()
