"""Shared base for every API schema."""

from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    # A response always carries every field, defaults included, so the OpenAPI output schema marks them required and
    # the generated TS types don't pad them with `?`. Request schemas keep defaulted fields optional.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
