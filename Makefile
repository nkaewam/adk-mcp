.PHONY: install build-index run build clean

install:
	uv sync

build-index:
	uv run src/adk_mcp/builder.py

run:
	uv run fastmcp run src/adk_mcp/server.py

build:
	uv build

clean:
	rm -rf src/adk_mcp/data
	rm -rf dist
	rm -rf .venv
	find . -type d -name "__pycache__" -exec rm -rf {} +
