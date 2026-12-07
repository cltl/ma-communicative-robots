"""Turn the output of the object recognition service into a short spoken
description, e.g. "This looks like a kitchen. I see a cup and two chairs."
"""
from collections import Counter
from typing import List, Optional, Tuple

from cltl.combot.infra.event import Event

# Annotation types set by the object recognition services, i.e.
# class_type(<package>.api.Object) of cltl-custom-object-recognition and
# cltl-custom-vlm-object-recognition. Kept as strings because those packages
# are not dependencies of this module.
OBJECT_TYPES = ("python-type:cltl.object_recognition.api.Object",
                "python-type:cltl.vlm_object_recognition.api.Object")
# Object.type of whole-image results, see cltl.object_recognition.api.
SCENE_TYPE = "scene"
SCENE_DESCRIPTION_TYPE = "scene_description"


def _get(obj, name):
    """Attribute or key access: payloads from the kombu bus may arrive as dicts."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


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


_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]


def _count_phrase(label: str, count: int) -> str:
    if count == 1:
        if label.endswith("s") and not label.endswith(("ss", "us")):
            # Already plural ("glasses", "blinds"): no article.
            return label
        return ("an " if label[0].lower() in "aeiou" else "a ") + label
    number = _NUMBERS[count] if count < len(_NUMBERS) else str(count)
    plural = label if label.endswith("s") else label + ("es" if label.endswith(("sh", "ch", "x")) else "s")

    return f"{number} {plural}"


def describe_objects(objects: List[Tuple[str, str]]) -> Optional[str]:
    """A short spoken description of recognised objects, or None if there are none.

    >>> describe_objects([("yolo", "cup"), ("yolo", "chair"), ("yolo", "chair"), (SCENE_TYPE, "kitchen")])
    'This looks like a kitchen. I see a cup and two chairs.'
    """
    sentences = []

    scenes = [label for obj_type, label in objects if obj_type == SCENE_TYPE]
    if scenes:
        sentences.append(f"This looks like {_count_phrase(scenes[0], 1)}.")

    sentences.extend(label.strip().rstrip(".") + "." for obj_type, label in objects
                     if obj_type == SCENE_DESCRIPTION_TYPE)

    counts = Counter(label for obj_type, label in objects
                     if obj_type not in (SCENE_TYPE, SCENE_DESCRIPTION_TYPE))
    if counts:
        phrases = [_count_phrase(label, count) for label, count in counts.items()]
        listed = phrases[0] if len(phrases) == 1 else ", ".join(phrases[:-1]) + " and " + phrases[-1]
        sentences.append(f"I see {listed}.")

    return " ".join(sentences) if sentences else None
