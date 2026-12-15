"""Infraestructura W3C MMI: bus de eventos, EMMA y componentes de modalidad."""

from .bus import EventBus, extension, mmi_event
from .emma import interpretation, make_emma, validate_emma
from .modality import IM_NAME, ModalityComponent

__all__ = ["EventBus", "extension", "mmi_event", "interpretation", "make_emma",
           "validate_emma", "IM_NAME", "ModalityComponent"]
