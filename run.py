"""Launch the loopback UI or configure credentials on the local host."""
import sys


def main() -> int:
    if len(sys.argv) > 1:
        if sys.argv[1] == 'configure-credentials':
            from app.configure_credentials import main as configure
            return configure(sys.argv[2:])
        print('Usage: network-map [configure-credentials {primary,secondary}]', file=sys.stderr)
        return 2

    import uvicorn
    from app.main import app
    uvicorn.run(app, host='127.0.0.1', port=8789, proxy_headers=False)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
