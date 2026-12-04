"""
models/intake — Data for the New Leads and Pipeline & Stage tabs.

Moved here from the standalone FirmXos_NewLeads app (Dec 2026). Plain data
classes plus the read-only queries behind them; every GHL call goes through
the dashboard's own ReadOnlyGhlClient / GhlLocationRepository.
"""

from models.intake.contact import Contact, TaggedContacts
from models.intake.pipeline import Opportunity, Pipeline, Stage
from models.intake.referral_config import ReferralConfig, SplitFirm

__all__ = ["Contact", "TaggedContacts", "Opportunity", "Pipeline", "Stage", "ReferralConfig", "SplitFirm"]
