#!/usr/bin/env python3
"""
Terminal Chat — a single-file mini project.

Features:
- Rooms: /join, /leave, /list, /switch, /rooms
- Messaging: public messages to room, /dm <user> <text> for direct messages
- Bots: /bot add <name> <type>, /bot list, /bot rm <name>
  - Bot types: echo, helper, pattern
- History: /history [n], /search <text>, timestamps
- Persistence: /save <file.json>, /load <file.json>, /export <file.txt>
- Identity: /nick <name>
- Misc: /clear, /help, /exit

Run:
  python terminal_chat.py
  python terminal_chat.py --nick Alice

Notes:
- This app simulates multiple participants locally. Bots and the "system"
  are simulated users. /dm lets you send private messages that show to you
  and the target if they exist (bots receive DMs too).
"""

from __future__ import annotations
import argparse
import json
import os
import shlex
import sys
from dataclasses import dataclass, asdict, field
from datetime import datetime
from typing import Dict, List, Optional, Set

# ---------------------------- Data Model ----------------------------

def now_ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

@dataclass
class Message:
    ts: str
    room: Optional[str]  # None for DM
    sender: str
    text: str
    to: Optional[str] = None  # DM target if any

    def pretty(self) -> str:
        if self.room is None and self.to:
            # DM
            return f"[{self.ts}] (DM) {self.sender} → {self.to}: {self.text}"
        elif self.room:
            return f"[{self.ts}] #{self.room} | {self.sender}: {self.text}"
        else:
            return f"[{self.ts}] {self.sender}: {self.text}"

@dataclass
class ChatRoom:
    name: str
    participants: Set[str] = field(default_factory=set)
    messages: List[Message] = field(default_factory=list)

    def post(self, msg: Message) -> None:
        self.messages.append(msg)

# ---------------------------- Bots ----------------------------

class Bot:
    """Base bot interface."""
    def __init__(self, name: str):
        self.name = name

    def on_room_message(self, room: ChatRoom, msg: Message) -> Optional[Message]:
        return None

    def on_dm(self, msg: Message) -> Optional[Message]:
        return Message(ts=now_ts(), room=None, sender=self.name, to=msg.sender,
                       text="(auto-reply) I received your DM.")

class EchoBot(Bot):
    def on_room_message(self, room: ChatRoom, msg: Message) -> Optional[Message]:
        if msg.sender == self.name:  # don't echo self
            return None
        # Echo if bot is mentioned
        if f"@{self.name}" in msg.text.lower():
            return Message(ts=now_ts(), room=room.name, sender=self.name,
                           text=f"echo: {msg.text.replace('@'+self.name, '').strip()}")

class HelperBot(Bot):
    HELP_TEXT = "Try commands: /help, /list, /rooms, /join general, /bot list, /history 10"
    def on_room_message(self, room: ChatRoom, msg: Message) -> Optional[Message]:
        low = msg.text.lower()
        if "help" in low or "how" in low:
            return Message(ts=now_ts(), room=room.name, sender=self.name,
                           text=self.HELP_TEXT)

class PatternBot(Bot):
    """Very tiny rule-based responses."""
    RULES = [
        ("hello", "Hi there! 👋"),
        ("hi", "Hello!"),
        ("thanks", "You're welcome."),
        ("bye", "Goodbye!"),
        ("error", "Have you tried turning it off and on again? 😄"),
        ("python", "Python is great for quick scripts and prototypes."),
    ]
    def on_room_message(self, room: ChatRoom, msg: Message) -> Optional[Message]:
        low = msg.text.lower()
        for key, resp in self.RULES:
            if key in low:
                return Message(ts=now_ts(), room=room.name, sender=self.name, text=resp)
        return None

# ---------------------------- Chat App ----------------------------

class ChatApp:
    def __init__(self, nick: str = "You"):
        self.nick = nick
        self.rooms: Dict[str, ChatRoom] = {}
        self.current_room: Optional[str] = None
        self.transcript: List[Message] = []
        # bots keyed by bot name
        self.bots: Dict[str, Bot] = {}
        # bootstrap
        self.ensure_room("general")
        self.join_room("general")
        self._system_msg(f"Welcome, {self.nick}! Type /help to see commands.")

    # ---- room management ----

    def ensure_room(self, name: str) -> ChatRoom:
        if name not in self.rooms:
            self.rooms[name] = ChatRoom(name=name)
        return self.rooms[name]

    def join_room(self, name: str) -> None:
        room = self.ensure_room(name)
        room.participants.add(self.nick)
        self.current_room = room.name
        self._system_msg(f"Joined #{room.name}")

    def leave_room(self, name: Optional[str] = None) -> None:
        target = name or self.current_room
        if not target or target not in self.rooms:
            self._system_msg("No such room selected.")
            return
        room = self.rooms[target]
        if self.nick in room.participants:
            room.participants.remove(self.nick)
        if self.current_room == target:
            self.current_room = None
        self._system_msg(f"Left #{target}")

    def list_rooms(self) -> None:
        if not self.rooms:
            print("No rooms.")
            return
        print("Rooms:")
        for r in self.rooms.values():
            mark = "*" if r.name == self.current_room else " "
            print(f" {mark} #{r.name}  ({len(r.participants)} online, {len(r.messages)} msgs)")

    def switch_room(self, name: str) -> None:
        if name not in self.rooms:
            self._system_msg(f"No room named '{name}'. Use /join to create.")
            return
        self.current_room = name
        self._system_msg(f"Switched to #{name}")

    # ---- messaging ----

    def post_room(self, text: str) -> None:
        if not self.current_room:
            self._system_msg("Join a room first with /join <name>.")
            return
        room = self.rooms[self.current_room]
        msg = Message(ts=now_ts(), room=room.name, sender=self.nick, text=text)
        room.post(msg)
        self.transcript.append(msg)
        print(msg.pretty())
        # let bots react
        self._deliver_to_bots(room, msg)

    def send_dm(self, to_user: str, text: str) -> None:
        msg = Message(ts=now_ts(), room=None, sender=self.nick, to=to_user, text=text)
        self.transcript.append(msg)
        print(msg.pretty())
        # If DM to a bot, let the bot respond
        bot = self.bots.get(to_user.lower())
        if bot:
            reply = bot.on_dm(msg)
            if reply:
                self.transcript.append(reply)
                print(reply.pretty())

    def room_history(self, n: int = 20) -> None:
        if not self.current_room:
            self._system_msg("No room selected.")
            return
        room = self.rooms[self.current_room]
        chunk = room.messages[-n:] if n > 0 else room.messages
        print(f"--- Last {len(chunk)} message(s) in #{room.name} ---")
        for m in chunk:
            print(m.pretty())

    def search(self, needle: str) -> None:
        needle_low = needle.lower()
        results = [m for m in self.transcript if needle_low in m.text.lower()]
        if not results:
            print("No matches.")
            return
        print(f"--- Search: '{needle}' ({len(results)} hit(s)) ---")
        for m in results[-50:]:  # limit last 50 matches
            print(m.pretty())

    # ---- bots ----

    def _deliver_to_bots(self, room: ChatRoom, msg: Message) -> None:
        for bot in self.bots.values():
            # make sure bot is "in the room"
            if bot.name not in room.participants:
                room.participants.add(bot.name)
            reply = bot.on_room_message(room, msg)
            if reply:
                room.post(reply)
                self.transcript.append(reply)
                print(reply.pretty())

    def bot_add(self, name: str, kind: str) -> None:
        key = name.lower()
        if key in self.bots:
            self._system_msg(f"Bot '{name}' already exists.")
            return
        if kind == "echo":
            bot = EchoBot(name)
        elif kind == "helper":
            bot = HelperBot(name)
        elif kind == "pattern":
            bot = PatternBot(name)
        else:
            self._system_msg("Unknown bot type. Use one of: echo, helper, pattern")
            return
        self.bots[key] = bot
        # join current room
        if self.current_room:
            self.rooms[self.current_room].participants.add(name)
        self._system_msg(f"Added bot '{name}' of type '{kind}'.")

    def bot_rm(self, name: str) -> None:
        key = name.lower()
        if key not in self.bots:
            self._system_msg(f"No such bot '{name}'.")
            return
        # remove from room participants
        for r in self.rooms.values():
            r.participants.discard(name)
        del self.bots[key]
        self._system_msg(f"Removed bot '{name}'.")

    def bot_list(self) -> None:
        if not self.bots:
            print("No bots. Add with: /bot add <name> <echo|helper|pattern>")
            return
        print("Bots:")
        for b in self.bots.values():
            print(f" - {b.name} ({b.__class__.__name__})")

    # ---- identity ----

    def set_nick(self, name: str) -> None:
        old = self.nick
        self.nick = name
        for r in self.rooms.values():
            if old in r.participants:
                r.participants.remove(old)
                r.participants.add(self.nick)
        self._system_msg(f"Nick changed to {self.nick}")

    # ---- persistence ----

    def save(self, path: str) -> None:
        data = {
            "nick": self.nick,
            "current_room": self.current_room,
            "rooms": {
                name: {
                    "participants": list(room.participants),
                    "messages": [asdict(m) for m in room.messages],
                } for name, room in self.rooms.items()
            },
            "transcript": [asdict(m) for m in self.transcript],
            "bots": {name: bot.__class__.__name__ for name, bot in self.bots.items()},
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        self._system_msg(f"Saved chat to {path}")

    def load(self, path: str) -> None:
        if not os.path.exists(path):
            self._system_msg(f"File not found: {path}")
            return
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.nick = data.get("nick", self.nick)
        self.current_room = data.get("current_room")
        # rebuild rooms
        self.rooms = {}
        for name, rd in data.get("rooms", {}).items():
            room = ChatRoom(name=name)
            room.participants = set(rd.get("participants", []))
            room.messages = [Message(**m) for m in rd.get("messages", [])]
            self.rooms[name] = room
        # transcript
        self.transcript = [Message(**m) for m in data.get("transcript", [])]
        # bots
        self.bots = {}
        for name, cls in data.get("bots", {}).items():
            if cls == "EchoBot":
                self.bots[name.lower()] = EchoBot(name)
            elif cls == "HelperBot":
                self.bots[name.lower()] = HelperBot(name)
            elif cls == "PatternBot":
                self.bots[name.lower()] = PatternBot(name)
        self._system_msg(f"Loaded chat from {path}")

    def export_txt(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            for m in self.transcript:
                f.write(m.pretty() + "\n")
        self._system_msg(f"Exported transcript to {path}")

    # ---- utils ----

    def clear(self) -> None:
        # attempt to clear screen cross-platform
        os.system("cls" if os.name == "nt" else "clear")

    def _system_msg(self, text: str) -> None:
        m = Message(ts=now_ts(), room=self.current_room, sender="system", text=text)
        if self.current_room:
            self.rooms[self.current_room].post(m)
        self.transcript.append(m)
        print(m.pretty())

    # ---- command handling ----

    def handle_input(self, line: str) -> bool:
        """Return False to exit."""
        line = line.rstrip("\n")
        if not line:
            return True

        if line.startswith("/"):
            return self._handle_command(line)
        else:
            self.post_room(line)
            return True

    def _handle_command(self, line: str) -> bool:
        try:
            parts = shlex.split(line)
        except ValueError:
            self._system_msg("Malformed command. Use quotes around arguments with spaces.")
            return True

        if not parts:
            return True

        cmd = parts[0].lower()

        if cmd in ("/exit", "/quit", "/q"):
            self._system_msg("Bye!")
            return False

        if cmd in ("/help", "/h"):
            print(
                "Commands:\n"
                "  /help                              Show this help\n"
                "  /nick <name>                       Change your nickname\n"
                "  /rooms                             List rooms\n"
                "  /join <room>                       Join (or create) a room\n"
                "  /leave [room]                      Leave current or named room\n"
                "  /switch <room>                     Switch current room\n"
                "  /list                              List participants in current room\n"
                "  /history [n]                       Show last n messages (default 20)\n"
                "  /search <text>                     Search transcript\n"
                "  /dm <user> <text>                  Send a direct message\n"
                "  /bot add <name> <echo|helper|pattern>\n"
                "  /bot list                          List bots\n"
                "  /bot rm <name>                     Remove a bot\n"
                "  /save <file.json>                  Save state to JSON\n"
                "  /load <file.json>                  Load state from JSON\n"
                "  /export <file.txt>                 Export transcript to text\n"
                "  /clear                             Clear the screen\n"
                "  /exit                              Quit\n"
            )
            return True

        if cmd == "/nick":
            if len(parts) < 2:
                self._system_msg("Usage: /nick <name>")
            else:
                self.set_nick(parts[1])
            return True

        if cmd == "/rooms":
            self.list_rooms()
            return True

        if cmd == "/join":
            if len(parts) < 2:
                self._system_msg("Usage: /join <room>")
            else:
                self.join_room(parts[1])
            return True

        if cmd == "/leave":
            name = parts[1] if len(parts) > 1 else None
            self.leave_room(name)
            return True

        if cmd == "/switch":
            if len(parts) < 2:
                self._system_msg("Usage: /switch <room>")
            else:
                self.switch_room(parts[1])
            return True

        if cmd == "/list":
            if not self.current_room:
                self._system_msg("No room selected.")
                return True
            room = self.rooms[self.current_room]
            print(f"Participants in #{room.name}: {', '.join(sorted(room.participants)) or '(none)'}")
            return True

        if cmd == "/history":
            n = 20
            if len(parts) > 1:
                try:
                    n = int(parts[1])
                except ValueError:
                    self._system_msg("Usage: /history [n]")
                    return True
            self.room_history(n)
            return True

        if cmd == "/search":
            if len(parts) < 2:
                self._system_msg("Usage: /search <text>")
            else:
                self.search(" ".join(parts[1:]))
            return True

        if cmd == "/dm":
            if len(parts) < 3:
                self._system_msg("Usage: /dm <user> <text>")
            else:
                to = parts[1]
                text = " ".join(parts[2:])
                self.send_dm(to, text)
            return True

        if cmd == "/bot":
            if len(parts) < 2:
                self._system_msg("Usage: /bot <add|list|rm> ...")
                return True
            sub = parts[1].lower()
            if sub == "add":
                if len(parts) < 4:
                    self._system_msg("Usage: /bot add <name> <echo|helper|pattern>")
                else:
                    self.bot_add(parts[2], parts[3])
            elif sub == "list":
                self.bot_list()
            elif sub == "rm":
                if len(parts) < 3:
                    self._system_msg("Usage: /bot rm <name>")
                else:
                    self.bot_rm(parts[2])
            else:
                self._system_msg("Usage: /bot <add|list|rm> ...")
            return True

        if cmd == "/save":
            if len(parts) < 2:
                self._system_msg("Usage: /save <file.json>")
            else:
                self.save(parts[1])
            return True

        if cmd == "/load":
            if len(parts) < 2:
                self._system_msg("Usage: /load <file.json>")
            else:
                self.load(parts[1])
            return True

        if cmd == "/export":
            if len(parts) < 2:
                self._system_msg("Usage: /export <file.txt>")
            else:
                self.export_txt(parts[1])
            return True

        if cmd == "/clear":
            self.clear()
            return True

        self._system_msg(f"Unknown command: {cmd}. Try /help")
        return True

# ---------------------------- Main ----------------------------

def main():
    parser = argparse.ArgumentParser(description="Terminal Chat mini project")
    parser.add_argument("--nick", default="You", help="start nickname (default: You)")
    args = parser.parse_args()

    app = ChatApp(nick=args.nick)

    # Add a default helper bot
    app.bot_add("helper", "helper")

    # Input loop
    while True:
        try:
            prompt = f"[#{app.current_room or '-'} {app.nick}]> "
            line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print("")
            app._system_msg("Bye!")
            break
        keep = app.handle_input(line)
        if not keep:
            break

if __name__ == "__main__":
    main()
