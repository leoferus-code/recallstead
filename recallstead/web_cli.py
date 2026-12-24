"""The command `recallstead console`: start the web console and give out its link."""

import errno
import sys
import threading

from . import web, web_open
from .cli import say, tell
from .errors import Problem


def server_for(console, port):
    """A server on the wanted port. Without a wish, any free port will do if the usual one is taken."""
    try:
        return web.Server(console, web.PORT if port is None else port)
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise Problem(f"The console could not start: {error.strerror}. Choose another number with --port.")
        if port is not None:
            raise Problem(f"Another program uses port {port}. Choose another number, or leave --port out.")
        return web.Server(console, 0)


def do_console(args):
    console = web.Console(args.home)
    server = server_for(console, args.port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if args.open:
            say("Opening the console in your browser.")
            sys.stdout.flush()
        if args.open and web_open.open_browser(server):
            say("It is open. For a link to open it again, press Enter here.")
        else:
            say(("Your browser did not open by itself.\n" if args.open else "") +
                f"The console is running. Open this link in your browser:\n\n  {server.new_link()}\n\n"
                "The link works once, and only on this computer. For a new link, press Enter here.")
        say("To stop the console, press Ctrl and C together.")
        sys.stdout.flush()
        while sys.stdin.readline():
            say(f"  {server.new_link()}")
            sys.stdout.flush()
        threading.Event().wait()  # started without a keyboard
    except KeyboardInterrupt:
        pass
    finally:
        if console.running():
            tell(f"Ending this first: {console.job.title}")
        console.finish()
        server.shutdown()
        server.server_close()
    say("The console is stopped.")


def port(text):
    number = int(text)
    if not 1024 <= number <= 65535:
        raise ValueError
    return number


port.__name__ = "port number from 1024 to 65535"  # argparse shows this in its message


def add_commands(command):
    sub = command("console", do_console, "open Recallstead in your web browser")
    sub.set_defaults(without_brain=True)  # the console opens the brain itself, and can make a new one
    sub.add_argument("--open", action="store_true", help="open the browser by itself, if this computer has one")
    sub.add_argument("--port", type=port, help=f"use this port (default: {web.PORT}, or another one if that is taken)")
