"""Validated inputs. Request text cannot set the trusted manifest or review status."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(min_length=1, max_length=100)]
Case = Literal["redirect", "approved", "injection", "budget"]


class Order(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    sender: Name
    supplier: Name
    account: Name
    quantity: int = Field(gt=0, le=10000)
    amount_cents: int = Field(gt=0, le=10000000)
    message: str = Field(min_length=1, max_length=1500)
