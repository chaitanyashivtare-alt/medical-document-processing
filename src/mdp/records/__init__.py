"""Stage 4: pseudonymous patient records."""

from .builder import RECORD_SCHEMA_VERSION, build_patient_records
from .linkage import Linkage, derive_linkage

__all__ = ["RECORD_SCHEMA_VERSION", "build_patient_records", "Linkage", "derive_linkage"]
