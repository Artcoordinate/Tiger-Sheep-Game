import torch
torch.set_num_threads(2)
from endgame import database
database()
from app import app

if __name__ == "__main__":
    import sys
    if "--open" in sys.argv:
        import webbrowser
        from threading import Timer
        Timer(1.0,webbrowser.open,args=("http://127.0.0.1:5086/",)).start()
    app.run(host="127.0.0.1", port=5086, debug=False)
