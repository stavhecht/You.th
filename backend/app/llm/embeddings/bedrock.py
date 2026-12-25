"""Amazon Titan Text Embeddings V2 through Bedrock, for the serverless deployment.

1024-d, the width of the vector columns, so moving to it from Ollama's
mxbai-embed-large is a re-embed (`scripts.reembed_sources`) and not a migration.
Titan has no query/document distinction, so both methods embed the same way.

Retrieval quality on Titan is unmeasured: run the retrieval suite after the
re-embed (`python -m evaluation.run --suite retrieval`).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.llm.embeddings.base import EmbeddingError

TITAN_V2 = "amazon.titan-embed-text-v2:0"
TITAN_DIMENSION = 1024


class BedrockEmbeddingProvider:
    def __init__(self, client: Any, model: str = TITAN_V2) -> None:
        self._client = client
        self._model = model

    @property
    def model_id(self) -> str:
        return f"bedrock/{self._model}"

    @property
    def dimension(self) -> int:
        return TITAN_DIMENSION

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        # One text per request: Titan's InvokeModel takes a single input. A run
        # embeds about seventy abstracts, so sequential calls cost seconds.
        return [await self.embed_query(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        body = json.dumps(
            {"inputText": text, "dimensions": TITAN_DIMENSION, "normalize": True}
        )
        try:
            response = await asyncio.to_thread(
                self._client.invoke_model, modelId=self._model, body=body
            )
            vector = json.loads(response["body"].read())["embedding"]
        except (BotoCoreError, ClientError, KeyError, ValueError) as exc:
            raise EmbeddingError(f"bedrock embedding failed: {exc}") from exc
        if len(vector) != TITAN_DIMENSION:
            raise EmbeddingError(
                f"bedrock returned {len(vector)} dimensions, expected {TITAN_DIMENSION}"
            )
        return [float(value) for value in vector]


def build_bedrock_provider(region: str, model: str = TITAN_V2) -> BedrockEmbeddingProvider:
    return BedrockEmbeddingProvider(boto3.client("bedrock-runtime", region_name=region), model)
