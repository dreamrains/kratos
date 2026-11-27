"""Read-only directory of packaged analysis-method materials."""
from flask import Blueprint, jsonify
from data_agent.skills.catalogue import method_catalogue

capability_admin_bp = Blueprint("capability_admin", __name__)

@capability_admin_bp.get("/skills")
def list_skills():
    return jsonify(method_catalogue(include_content=True)[0])
