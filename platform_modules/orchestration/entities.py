"""Build candidate entities. This graph never receives credentials or database tools."""
import json
from typing import TypedDict

from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str
    relation: str = Field(min_length=1,max_length=100)


class Entity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1,max_length=128)
    fields: list[int] = Field(min_length=1)
    meaning: str = Field(default="",max_length=500)
    links: list[Edge] = Field(default_factory=list,max_length=32)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entities: list[Entity] = Field(min_length=1,max_length=2000)


class State(TypedDict, total=False):
    fields: list[dict]
    groups: dict
    proposal: dict
    validated: dict


def group(state):
    groups = {}
    for i,field in enumerate(state["fields"]):
        groups.setdefault(field["group"],[]).append(i)
    return {"groups":groups}


def validate(state):
    proposal = Proposal.model_validate(state["proposal"],strict=True)
    names = {e.name for e in proposal.entities}
    if len({n.strip().casefold() for n in names if n.strip()}) != len(names):
        raise ValueError("Use distinct, non-empty entity names.")
    for entity in proposal.entities:
        distinct = {(link.target,link.relation.strip().casefold()) for link in entity.links if link.relation.strip()}
        if len(distinct) != len(entity.links):
            raise ValueError("Relationships must be distinct and named.")
    indices = sorted(i for entity in proposal.entities for i in entity.fields)
    if len(names)!=len(proposal.entities) or indices != list(range(len(state["fields"]))):
        raise ValueError("Every selected field must belong to exactly one uniquely named entity.")
    if any(edge.target not in names for e in proposal.entities for edge in e.links):
        raise ValueError("Relationships must point to a selected entity.")
    return {"validated":proposal.model_dump()}


def build(fields, provider=None):
    def propose(state):
        if provider is not None:
            return {"proposal":json.loads(provider())}
        return {"proposal":{"entities":[{"name":name,"fields":indices}
                                        for name,indices in state["groups"].items()]}}
    graph = StateGraph(State)
    graph.add_sequence([group,propose,validate])
    graph.add_edge(START,"group")
    graph.add_edge("validate",END)
    with tracing_context(enabled=False):
        return graph.compile().invoke({"fields":fields})["validated"]
