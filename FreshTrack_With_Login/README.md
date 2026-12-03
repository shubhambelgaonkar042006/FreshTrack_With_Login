# FreshTrack – Food Waste & Expiry Management

## Features
- User registration, login and logout
- Secure password hashing (Werkzeug)
- Separate food inventory and waste records for each account
- Dashboard, expiry alerts, search/category filter and waste tracking
- SQLite database created automatically

## Requirements
- Windows 10/11
- Python 3.9 or newer

## Run on Windows
1. Extract this ZIP file.
2. Open the extracted `FreshTrack_With_Login` folder in VS Code.
3. Open Terminal → New Terminal.
4. Install dependencies:
   `python -m pip install -r requirements.txt`
5. Start the app:
   `python app.py`
6. Open `http://127.0.0.1:5000` in your browser.
7. Select **Create an account**, register with your name/email/password, then log in.

Keep the terminal open while using the website. Press Ctrl+C in the terminal to stop it.

## Database
The app creates `food_waste.db` beside `app.py` on first run. Do not upload this database if it contains personal data.

If you already used the earlier FreshTrack version, keep your existing `food_waste.db` in the same folder. The updated app adds user ownership fields and assigns the existing demo records to the first account registered.

## Security notes
- Passwords are stored as salted hashes, not plain text.
- Each account can access only its own inventory and waste records.
- The built-in secret key is for local classroom testing only. Before deploying publicly, set a strong random `FRESHTRACK_SECRET_KEY` environment variable and enable HTTPS (`FRESHTRACK_HTTPS=1`).
- This is a learning project, not a production-ready identity platform. Add CSRF protection, rate limiting, secure secret management and HTTPS deployment configuration before public production use.
