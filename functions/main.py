from firebase_functions import https_fn, options
from firebase_admin import initialize_app, firestore
import json
import os

initialize_app()

# Defaults reproduce the current deployment in radanalyzer-flashcards exactly:
# function "app" on the (default) Firestore database. functions/.env.radanalyzer
# overrides both when deploying into project radanalyzer, where the function
# must not clash with existing functions and data lives in a named database.
_FIRESTORE_DB = os.environ.get("FLASHCARDS_FIRESTORE_DB", "(default)")
_FUNCTION_NAME = os.environ.get("FLASHCARDS_FUNCTION_NAME", "app")

db = (
    firestore.client()
    if _FIRESTORE_DB == "(default)"
    else firestore.client(database_id=_FIRESTORE_DB)
)

_on_request = https_fn.on_request(
    cors=options.CorsOptions(cors_origins="*", cors_methods=["GET", "POST"])
)


def _handle(req: https_fn.Request) -> https_fn.Response:
    path = req.path.replace("/api", "", 1)

    if req.method == "GET" and "/cards/" in path:
        pin = path.split("/")[-1]
        try:
            doc = db.collection("flashcards").document(pin).get()
            cards = doc.to_dict().get("cards", []) if doc.exists else []
            return https_fn.Response(json.dumps(cards), content_type="application/json")
        except Exception as e:
            print(f"Error loading cards: {e}")
            return https_fn.Response("[]", content_type="application/json")

    elif req.method == "POST" and "/cards/" in path:
        pin = path.split("/")[-1]
        try:
            cards = req.get_json()
            db.collection("flashcards").document(pin).set({
                "cards": cards,
                "updatedAt": firestore.SERVER_TIMESTAMP
            })
            return https_fn.Response('{"success": true}', content_type="application/json")
        except Exception as e:
            print(f"Error saving cards: {e}")
            return https_fn.Response('{"error": "Failed to save cards"}',
                                   status=500, content_type="application/json")

    return https_fn.Response(f"Path: {path}, Method: {req.method}", status=404)


# The Firebase CLI names a Python function after its def, so exactly one of
# these is defined per deployment (the env is the same at discovery and runtime).
if _FUNCTION_NAME == "flashcards_api":
    @_on_request
    def flashcards_api(req: https_fn.Request) -> https_fn.Response:
        return _handle(req)
else:
    @_on_request
    def app(req: https_fn.Request) -> https_fn.Response:
        return _handle(req)
