from datetime import UTC, datetime, timedelta

from bson import ObjectId

from jobs import resurrect


class Collection:
    def __init__(self, docs=(), matches=()):
        self.docs = list(docs)
        self.matches = list(matches)

    def find(self, flt, projection=None):
        return list(self.docs)

    def find_one(self, flt):
        for doc in self.docs:
            if all(doc.get(key) == value for key, value in flt.items()):
                return doc
        return None

    def aggregate(self, pipeline):
        return list(self.matches)

    def insert_one(self, doc):
        self.docs.append(doc)


class Client:
    def __init__(self, db):
        self.db = db

    def __getitem__(self, name):
        return self.db

    def close(self):
        pass


def test_a_second_run_does_not_repeat_the_notification(monkeypatch):
    project_id = ObjectId()
    fragment = {"_id": ObjectId(), "user_id": "u1", "embedding": [1.0]}
    match = {"project_id": str(project_id), "score": 0.9}
    db = {
        "fragments": Collection([fragment], matches=[match, match]),
        "projects": Collection([{
            "_id": project_id, "user_id": "u1",
            "last_activity_at": datetime.now(UTC) - timedelta(days=60),
        }]),
        "notifications": Collection(),
    }
    monkeypatch.setenv("MONGODB_CONNECTION_STRING", "mongodb://unused")
    monkeypatch.setattr(resurrect, "MongoClient", lambda uri: Client(db))

    resurrect.run()
    resurrect.run()

    assert len(db["notifications"].docs) == 1
