import re

from opensearchpy import NotFoundError, OpenSearch, RequestError, helpers

from .base import Filters, Hit

KEYWORD, FLAG = {"type": "keyword"}, {"type": "boolean"}


class OpenSearchIndex:
    def __init__(self, url: str, name: str, embed_model: str):
        # Vectors of different models cannot be mixed, so each model gets its own index
        self.name = f"{name}-{re.sub(r'[^a-z0-9]+', '-', embed_model.lower()).strip('-')}"
        self.client = OpenSearch(url, timeout=30, max_retries=2, retry_on_timeout=True)

    def ensure(self, dimension: int) -> bool:
        if self.client.indices.exists(index=self.name):
            return False
        text = {"type": "text", "analyzer": "english"}
        body = {
            "settings": {"index": {"knn": True, "number_of_shards": 1, "number_of_replicas": 0}},
            "mappings": {
                "dynamic": "strict",
                "properties": {
                    "chunk_text": text,
                    "embedding": {
                        "type": "knn_vector",
                        "dimension": dimension,
                        "method": {"name": "hnsw", "engine": "lucene", "space_type": "cosinesimil"},
                    },
                    "doc_id": KEYWORD, "source": KEYWORD, "chunk_no": {"type": "integer"},
                    "section": KEYWORD, "page": {"type": "integer"}, "mime": KEYWORD,
                    "doc_code": KEYWORD, "version": KEYWORD, "effective_date": KEYWORD,
                    "file_name": KEYWORD, "folder": KEYWORD, "folders": KEYWORD, "link": KEYWORD,
                    "archived": FLAG, "restricted": FLAG,
                },
            },
        }  # fmt: skip
        try:
            self.client.indices.create(index=self.name, body=body)
        except RequestError as e:
            if e.error != "resource_already_exists_exception":
                raise
            return False
        return True

    def replace(self, doc_id, rows):
        helpers.bulk(
            self.client,
            [
                {"_index": self.name, "_id": f"{doc_id}:{r['chunk_no']}", "_source": r}
                for r in rows
            ],
            refresh=True,
        )
        # The new text is in place; now drop what is left of a longer old version
        self._by_query("delete_by_query", doc_id, {"range": {"chunk_no": {"gte": len(rows)}}})

    def update(self, doc_id, fields):
        script = {"source": "ctx._source.putAll(params)", "params": fields}
        self._by_query("update_by_query", doc_id, script=script)

    def delete(self, doc_id):
        self._by_query("delete_by_query", doc_id)

    def clear(self):
        self.client.delete_by_query(
            index=self.name, body={"query": {"match_all": {}}}, params={"refresh": "true"}
        )

    def _by_query(self, action, doc_id, extra=None, **body):
        must = [{"term": {"doc_id": doc_id}}] + ([extra] if extra else [])
        body["query"] = {"bool": {"filter": must}}
        getattr(self.client, action)(index=self.name, body=body, params={"refresh": "true"})

    def by_vector(self, vector, filters, size):
        query = {
            "knn": {
                "embedding": {
                    "vector": vector.tolist(),
                    "k": size,
                    "filter": {"bool": {"filter": _where(filters)}},
                }
            }
        }
        # Lucene reports (1 + cosine) / 2
        return [Hit(h["_id"], h["_source"], 2 * h["_score"] - 1) for h in self._search(query, size)]

    def by_keywords(self, text, filters, size):
        query = {
            "bool": {"must": [{"match": {"chunk_text": text}}], "filter": _where(filters)}
        }
        return [Hit(h["_id"], h["_source"]) for h in self._search(query, size)]

    def beginnings(self) -> dict[str, str]:
        hits = self._search({"term": {"chunk_no": 0}}, 10_000)
        return {h["_source"]["doc_id"]: h["_source"]["chunk_text"] for h in hits}

    def _search(self, query, size):
        body = {"size": size, "query": query, "_source": {"excludes": ["embedding"]}}
        try:
            return self.client.search(index=self.name, body=body)["hits"]["hits"]
        except NotFoundError:  # nothing was synced yet
            return []


def _where(f: Filters) -> list[dict]:
    where = []
    if not f.allow_restricted:
        where.append({"term": {"restricted": False}})
    if not f.include_archived:
        where.append({"term": {"archived": False}})
    if f.folder:
        where.append({"term": {"folders": f.folder.strip("/").lower()}})
    if f.file_names:
        where.append({"terms": {"file_name": f.file_names}})
    if f.doc_ids:
        where.append({"terms": {"doc_id": f.doc_ids}})
    if f.file_type:
        is_image = {"prefix": {"mime": "image/"}}
        where.append(is_image if f.file_type == "image" else {"bool": {"must_not": is_image}})
    return where
