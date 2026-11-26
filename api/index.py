import sys
from pathlib import Path

# Add project root and repo directory to sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

REPO_DIR = ROOT_DIR / "repo"
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from server import app

class VercelPathMiddleware:
    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        matched = environ.get('HTTP_X_MATCHED_PATH') or environ.get('HTTP_X_FORWARDED_URI') or environ.get('HTTP_X_NOW_ROUTE_MATCHES')
        if matched:
            clean_path = matched.split('?')[0]
            if clean_path and clean_path not in ('/api/index.py', '/api/index', '/api'):
                environ['PATH_INFO'] = clean_path
            elif clean_path in ('/api/index.py', '/api/index', '/api'):
                environ['PATH_INFO'] = '/'
        elif environ.get('PATH_INFO') in ('/api/index', '/api/index.py', '/api', '/index.py'):
            environ['PATH_INFO'] = '/'
        return self.wsgi_app(environ, start_response)

app.wsgi_app = VercelPathMiddleware(app.wsgi_app)
