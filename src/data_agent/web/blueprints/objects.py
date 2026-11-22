"""Project management endpoints."""

from flask import Blueprint, jsonify, request

from data_agent.project_manager import get_project_manager

objects_bp = Blueprint("projects", __name__)


@objects_bp.get("/projects")
def list_projects():
    mgr = get_project_manager()
    return jsonify(mgr.list_projects())


@objects_bp.post("/projects")
def create_project():
    data = request.get_json(force=True)
    name = data.get("name", "")
    description = data.get("description", "")
    if not name:
        return jsonify({"error": "name is required"}), 400

    mgr = get_project_manager()
    try:
        project = mgr.create(name, description=description)
        return jsonify(project)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except FileExistsError as e:
        return jsonify({"error": str(e)}), 409
