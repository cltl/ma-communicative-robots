import logging

from cltl.combot.infra.container import InfraContainer
from cltl.combot.infra.di_container import singleton

from cltl.demo_tenant.api import DayInterviewer
from cltl.demo_tenant.day_interviewer import DayInterviewerImpl
from cltl.demo_tenant.service import DayInterviewerService

logger = logging.getLogger(__name__)


class DayInterviewerContainer(InfraContainer):
    @property
    @singleton
    def interviewer(self) -> DayInterviewer:
        logger.info("Starting theh interviewer")
        return DayInterviewerImpl.from_config(self.config_manager)

    @property
    @singleton
    def interview_service(self) -> DayInterviewerService:
        return DayInterviewerService.from_config(self.interviewer, self.event_bus, self.resource_manager, self.config_manager)

    def start(self):
        logger.info("Start Interviewer")
        super().start()
        self.interview_service.start()

    def stop(self):
        try:
            logger.info("Stop Interviewer")
            self.interview_service.stop()
        finally:
            super().stop()
