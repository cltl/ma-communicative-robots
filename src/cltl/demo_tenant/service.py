import logging
import re
from collections import defaultdict, deque
from typing import Callable, Dict, List, Optional, Tuple

from cltl.combot.event.emissor import TextSignalEvent
from cltl.combot.infra.config import ConfigurationManager
from cltl.combot.infra.event import Event, EventBus
from cltl.combot.infra.event.util import extract_scenario_id
from cltl.combot.infra.resource import ResourceManager
from cltl.combot.infra.time_util import timestamp_now
from cltl.combot.infra.topic_worker import TopicWorker
from emissor.representation.scenario import TextSignal

from cltl.demo_tenant.api import DayInterviewer
from cltl.demo_tenant.describe_objects import describe_objects, extract_objects

logger = logging.getLogger(__name__)

# Annotation types set by the object recognition services, i.e.
# class_type(<package>.api.Object) of cltl-custom-object-recognition and
# cltl-custom-vlm-object-recognition. Kept as strings because those packages
# are not dependencies of this module.
OBJECT_TYPES = ("python-type:cltl.object_recognition.api.Object",
                "python-type:cltl.vlm_object_recognition.api.Object")
# Object.type of whole-image results, see cltl.object_recognition.api.
SCENE_TYPE = "scene"
SCENE_DESCRIPTION_TYPE = "scene_description"
NR_OF_HISTORY_TURNS = 12
# Utterances that are answered with the latest object description without
# asking the LLM; compared after lowercasing and removing punctuation. Any
# other phrasing is classified by the LLM, see _is_look_request.
LOOK = {"what do you see", "what did you see", "what is there", "what's there",
        "what can you see", "describe what you see"}
NOTHING_SEEN = "I don't see anything at the moment."
_PUNCTUATION = re.compile(r"[^\w\s]")
def _get(obj, name):
    """Attribute or key access: payloads from the kombu bus may arrive as dicts."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)

class DayInterviewerService:
    """
    Answers user utterances with an LLM. Objects recognised by the object
    recognition service are kept per scenario and given to the LLM as what
    the agent currently sees. Every scenario (session) gets its own
    interviewer, made with the given factory at its first utterance, which is
    answered with the greeting of the interviewer.
    """
    @classmethod
    def from_config(cls, interviewer_factory: Callable[[], DayInterviewer], event_bus: EventBus, resource_manager: ResourceManager,
                    config_manager: ConfigurationManager):
        config = config_manager.get_config("cltl.interviewer")
        topic_object = config.get("topic_object") if "topic_object" in config else None
        input_topic = config.get("topic_in")
        output_topic = config.get("topic_out")
        return cls(input_topic, output_topic, topic_object,
                   interviewer_factory, event_bus, resource_manager)

    def __init__(self, input_topic: str, output_topic: str, object_topic: Optional[str],
                 interviewer_factory: Callable[[], DayInterviewer],
                 event_bus: EventBus, resource_manager: ResourceManager):
        self._interviewer_factory = interviewer_factory
        self._interviewers: Dict[str, DayInterviewer] = {}
        # the scenarios in which the agent already said that the interview is finished
        self._closed = set()
        self._event_bus = event_bus
        self._resource_manager = resource_manager
        self._input_topic = input_topic
        self._output_topic = output_topic
        self._object_topic = object_topic
        self._history = defaultdict(lambda: deque(maxlen=NR_OF_HISTORY_TURNS))
        self._observations = {}
        self._last_description = {}
        self._topic_worker = None

    def start(self, timeout=30):
        topics = [self._input_topic] + ([self._object_topic] if self._object_topic else [])
        self._topic_worker = TopicWorker(topics, self._event_bus, provides=[self._output_topic],
                                         resource_manager=self._resource_manager, processor=self._process,
                                         buffer_size=64, name=self.__class__.__name__)
        self._topic_worker.start().wait()

    def stop(self):
        if not self._topic_worker:
            return

        self._topic_worker.stop()
        self._topic_worker.await_stop()
        self._topic_worker = None

    def _process(self, event: Event):
        if self._object_topic and event.metadata.topic == self._object_topic:
            self._process_object(event)
        elif event.metadata.topic == self._input_topic:
            self._process_text(event)
        else:
            logger.warning("Ignoring event on unexpected topic %s", event.metadata.topic)

    def _process_text(self, event: Event[TextSignalEvent]):
        text = event.payload.signal.text
        if not text or not text.strip():
            return

        scenario_id = extract_scenario_id(event)
        if scenario_id not in self._interviewers:
            # the first utterance of a session (e.g. "yes", agreeing to talk) is not an answer to a question yet:
            # the interviewer opens with its greeting, which asks for the name of the user
            logger.info("New interviewer for scenario %s", scenario_id)
            interviewer = self._interviewer_factory()
            self._interviewers[scenario_id] = interviewer
            response = interviewer.start()
        else:
            interviewer = self._interviewers[scenario_id]
            if not getattr(interviewer, "done", False):
                response = interviewer.respond(text)
            elif scenario_id not in self._closed:
                # the interview was closed with a stop word: say so once, then stay silent for this session
                self._closed.add(scenario_id)
                response = "The interview is finished. Start a new session to tell me about another day."
            else:
                response = None

        if not response:
            return

        self._event_bus.publish(self._output_topic,
                                Event.for_scenario_payload(scenario_id, self._create_payload(response, scenario_id),
                                                           source=event))

    def _process_object(self, event: Event):
        scenario_id = extract_scenario_id(event)
        objects = extract_objects(event)
        self._observations[scenario_id] = list(dict.fromkeys(label for _, label in objects))
        description = describe_objects(objects)
        self._last_description[scenario_id] = description
        self._event_bus.publish(self._output_topic,
                                Event.for_scenario_payload(scenario_id, self._create_payload(description, scenario_id),
                                                           source=event))
        logger.info("Observations for scenario %s: %s", scenario_id, self._observations[scenario_id])


    def extract_objects(event: Event) -> List[Tuple[str, str]]:
        """The (type, label) of every recognised object in an ObjectRecognitionEvent.

        The type is Object.type: the detection model for detected objects, or
        SCENE_TYPE / SCENE_DESCRIPTION_TYPE for whole-image results.
        """
        objects = []
        for mention in _get(event.payload, "mentions") or []:
            for annotation in _get(mention, "annotations") or []:
                value = _get(annotation, "value")
                label = _get(value, "label")
                if _get(annotation, "type") in OBJECT_TYPES and label:
                    objects.append((_get(value, "type"), label))

        return objects

    def _create_payload(self, response, scenario_id):
        signal = TextSignal.for_scenario(scenario_id, timestamp_now(), timestamp_now(), None, response)
        # for_agent, not for_speaker: annotates the signal as coming from the
        # agent, which is what puts the reply on the agent's side of the chat.
        return TextSignalEvent.for_agent(signal)

