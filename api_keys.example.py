"""
api_keys.example.py

Copy this file to api_keys.py and fill in your own values:

    cp api_keys.example.py api_keys.py        (macOS / Linux)
    copy api_keys.example.py api_keys.py      (Windows)

api_keys.py is listed in .gitignore, so it never reaches GitHub. On a deployed
host (Vercel, Render) you do NOT create this file - you set the same names as
environment variables in the dashboard instead, and app.py reads those first.
"""

# MongoDB Atlas connection string.
MONGODB_URI = "mongodb+srv://USERNAME:PASSWORD@cluster0.xxxxx.mongodb.net/bharakorbo?appName=Cluster0"

# Signs the session cookie. Any long random string; keep it stable or everyone
# gets logged out whenever it changes.
SECRET_KEY = "change-me-to-something-long-and-random"

# Google Cloud Console -> enable "Maps Embed API" -> create an API key.
# Leave empty to fall back to the keyless Google Maps embed.
GOOGLE_MAPS_API_KEY = ""
