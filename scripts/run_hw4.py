"""Local-only launcher. Reuses installed dependencies; no automatic package changes."""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('TIGER_ENGINE','alphazero')
from app import app

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=5000)
    args=parser.parse_args()
    if not 1024<=args.port<=65535:parser.error('port must be between 1024 and 65535')
    app.run(host='127.0.0.1',port=args.port,threaded=True,debug=False)
