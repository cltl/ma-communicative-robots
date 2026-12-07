import abc
from typing import List, Optional, Tuple


class DayInterviewer(abc.ABC):
    """A conversational agent backed by a large language model."""

    def respond(self, statement: str, history: List[Tuple[str, str]] = None,
                observations: List[str] = None) -> Optional[str]:
        """
        Parameters
        ----------
        statement : str
            The user utterance to respond to.
        history : List[Tuple[str, str]]
            The preceding turns of the conversation, oldest first, as
            (role, text) pairs with role "user" or "assistant".
        observations : List[str]
            What the agent currently perceives, e.g. labels of recognised
            objects, or an empty list.

        Returns
        -------
        Optional[str]
            The response, or None if the statement should not be responded to.
        """
        raise NotImplementedError()

    def is_look_request(self, statement: str) -> bool:
        """
        Parameters
        ----------
        statement : str
            A user utterance.

        Returns
        -------
        bool
            True if the user asks the agent to look around or to tell what it
            currently sees, e.g. "What's in front of you?".
        """
        raise NotImplementedError()
