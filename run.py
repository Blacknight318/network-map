"""Launch Network Map with the intended loopback-only listener."""

import uvicorn
from app.main import app

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8789, proxy_headers=False)
