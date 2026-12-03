from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Source = Literal["jobs", "posts", "people"]


def _clean(values: list[str]) -> list[str]:
    seen, out = set(), []
    for v in values or []:
        v = (v or "").strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return out


class SearchParams(BaseModel):
    # Who is using the tool
    #   freelancer: has skills, wants work (job listings, hiring posts, prospective clients)
    #   business:   sells a service/product (often via a website), wants buyers
    mode: Literal["freelancer", "business"] = "business"

    # Freelancer inputs
    skills: list[str] = []
    sources: list[Source] = ["people"]
    remote_only: bool = False

    # Business inputs (for freelancers, "roles" = the job titles they offer, optional)
    roles: list[str] = []
    website_url: str = Field("", max_length=300)

    # Shared filters
    seniority: list[str] = []
    industries: list[str] = []
    locations: list[str] = []
    company_sizes: list[str] = []
    target_companies: list[str] = []
    keywords: list[str] = []
    exclude_keywords: list[str] = []

    # What the user offers / their pitch (used by the Lead Qualifier to score fit)
    offering: str = Field("", max_length=1500)

    max_leads: int = Field(25, ge=1, le=100)
    require_contact: bool = True
    skip_previously_found: bool = True

    @field_validator(
        "skills", "roles", "seniority", "industries", "locations",
        "company_sizes", "target_companies", "keywords", "exclude_keywords",
    )
    @classmethod
    def clean_lists(cls, v: list[str]) -> list[str]:
        return _clean(v)

    @field_validator("website_url")
    @classmethod
    def clean_url(cls, v: str) -> str:
        v = (v or "").strip()
        if v and not v.lower().startswith(("http://", "https://")):
            v = "https://" + v
        return v

    @model_validator(mode="after")
    def check_mode(self):
        if self.mode == "freelancer":
            if not (self.skills or self.roles):
                raise ValueError("Add at least one skill")
            if not self.sources:
                self.sources = ["jobs", "posts"]
        else:
            if not self.roles:
                raise ValueError("Add at least one target role")
            self.sources = ["people"]
        return self
