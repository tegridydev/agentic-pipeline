"""Terminal-safe display and interactive console controls."""
import json
import os
import shutil
import sys
import unicodedata

def display(value):
    """Do not let filenames, model identifiers or service errors emit terminal controls."""
    return ''.join(c if not unicodedata.category(c).startswith('C') else '?' for c in str(value))


class Console:
    def __init__(self):
        self.colour = (sys.stdout.isatty() and os.environ.get('TERM') not in (None, 'dumb')
                       and 'NO_COLOR' not in os.environ
                       and (os.name != 'nt' or bool(os.environ.get('WT_SESSION'))))
        self.width = max(24, min(64, shutil.get_terminal_size((64, 24)).columns))

    def tone(self, text, colour='36'):
        return f'\033[{colour}m{text}\033[0m' if self.colour else text

    def heading(self, title, subtitle=''):
        print('\n' + self.tone('=' * self.width, '90'))
        print(self.tone(display(title), '1;35'))
        if subtitle:
            print(display(subtitle))
        print(self.tone('=' * self.width, '90'))

    def line(self, message=''):
        print(display(message))

    def status(self, label, state, detail=''):
        colour = '32' if state == 'OK' else '33' if state in ('REVIEW', 'SKIP', 'PARTIAL') else '31'
        print(f'  {self.tone(state.ljust(6), colour)} {display(label)}' + (f'  |  {display(detail)}' if detail else ''))

    def ask(self, label, default=None):
        value = input(display(label) + (f' [{display(default)}]' if default is not None else '') + ': ').strip()
        return value or (default if default is not None else '')

    def yes(self, label):
        return self.ask(label + ' (y/N)').lower() in ('y', 'yes')

    def choose(self, title, options, *, back='Back'):
        """Return the associated value, not a parsed shell command."""
        self.heading(title)
        for index, (label, _) in enumerate(options, 1):
            print(f'  {self.tone(str(index).rjust(2), "36")}  {display(label)}')
        print(f'   0  {back}')
        while True:
            choice = self.ask('Select')
            if choice == '0':
                return None
            if choice.isascii() and choice.isdecimal() and len(choice) <= 5:
                index = int(choice)
                if 1 <= index <= len(options):
                    return options[index - 1][1]
            self.line('Enter a number from the menu, or 0 to go back.')

    def json(self, value):
        print(json.dumps(value, indent=2, ensure_ascii=True))
