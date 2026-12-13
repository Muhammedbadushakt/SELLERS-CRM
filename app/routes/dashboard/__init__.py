from flask import Blueprint, request, jsonify, make_response

from flask_jwt_extended import jwt_required

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")



@dashboard_bp.route('/',methods=['GET','POST'])
def dashboard():
    return
