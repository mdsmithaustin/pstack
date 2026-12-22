from .composer import Composer
from .parser import Parser
from .reader import Reader
from .resolver import BaseResolver
from .scanner import Scanner


class NodeLoader(Reader, Scanner, Parser, Composer, BaseResolver):
    DEFAULT_SCALAR_TAG = None

    def __init__(self, stream):
        Reader.__init__(self, stream)
        Scanner.__init__(self)
        Parser.__init__(self)
        Composer.__init__(self)
        BaseResolver.__init__(self)
