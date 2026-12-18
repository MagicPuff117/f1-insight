"""Опциональный MCP stdio для клиентов вне веб-приложения."""
from mcp.server import MCPServer
from pydantic import Field
from typing import Annotated

from .news import feed

server = MCPServer(name="f1-insight-news", version="1.0.0")


@server.tool()
def latest_f1_news(query: str = "", limit: Annotated[int, Field(ge=1, le=30)] = 10) -> dict:
    """Свежие публикации F1. Фильтр по заголовку или анонсу, без генерации."""
    data = feed()
    data["items"] = [i for i in data["items"] if query.casefold() in
                     (i["title"] + " " + i["excerpt"]).casefold()][:limit]
    return data


if __name__ == "__main__":
    server.run(transport="stdio")
