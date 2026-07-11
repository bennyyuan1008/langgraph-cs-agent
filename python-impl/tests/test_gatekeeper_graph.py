"""test_gatekeeper_graph.py — 条件路由单元测试"""
import sys
sys.path.insert(0, '/mnt/workspace/project/smart-cs-multi-agent-main/python-impl')
from agents.supervisor import gatekeeper_router


def test_route_greeting():
    assert gatekeeper_router({"gate_decision": "greeting"}) == "terminate"


def test_route_clarify():
    assert gatekeeper_router({"gate_decision": "clarify"}) == "terminate"


def test_route_pass_through():
    assert gatekeeper_router({"gate_decision": "pass_through"}) == "pass_through"


def test_route_default():
    assert gatekeeper_router({}) == "pass_through"


def test_route_unknown_value():
    assert gatekeeper_router({"gate_decision": "xxx"}) == "pass_through"
