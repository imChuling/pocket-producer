import asyncio
import os
import threading

import firebase_admin
from fastapi import Header, HTTPException
from firebase_admin import auth, credentials

_app = None
_init_lock = threading.Lock()


def _init_firebase():
    global _app
    if _app is None:
        cred_path = os.environ.get("FIREBASE_CREDENTIALS_PATH")
        if cred_path:
            cred = credentials.Certificate(cred_path)
            _app = firebase_admin.initialize_app(cred)
        else:
            _app = firebase_admin.initialize_app()


def _verify(token: str):
    with _init_lock:
        _init_firebase()
    # The SDK may fetch signing certificates on the first request.
    return auth.verify_id_token(token)


async def verify_firebase_token(authorization: str = Header(...)) -> str:
    """Return the uid from the Bearer Firebase ID token; 401 if the token is invalid."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid auth header")
    token = authorization[7:]
    try:
        decoded = await asyncio.to_thread(_verify, token)
        return decoded["uid"]
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
