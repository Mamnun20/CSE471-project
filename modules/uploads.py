import os
import uuid
from flask import current_app


def save_upload_file(file_storage):
    if not file_storage or file_storage.filename == "":
        return ""
    ext = os.path.splitext(file_storage.filename)[1]
    filename = f"{uuid.uuid4().hex}{ext}"
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], filename)
    file_storage.save(path)
    # Served by the /media/<filename> route in app.py, which reads from
    # UPLOAD_FOLDER wherever that points - static/uploads locally, /tmp on a
    # serverless host.
    return f"/media/{filename}"
