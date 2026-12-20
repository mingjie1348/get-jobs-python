"""Legacy surface kept stable so the 104 HTTP endpoints need no changes.

The old schema had four near-duplicate tables per concern. The new schema has
one table per concern; these maps let the compatibility layer present exactly
the same logical table names and column lists as before.
"""
from __future__ import annotations

CONFIG_TABLES = {
    "boss": "boss_config", "liepin": "liepin_config",
    "51job": "job51_config", "zhilian": "zhilian_config",
}
DATA_TABLES = {
    "boss": "boss_data", "liepin": "liepin_data",
    "51job": "job51_data", "zhilian": "zhilian_data",
}
OPTION_TABLES = {
    "boss": "boss_option", "liepin": "liepin_option",
    "51job": "job51_option", "zhilian": "zhilian_option",
}
PLATFORMS = tuple(CONFIG_TABLES.keys())

CONFIG_TABLE_TO_PLATFORM = {v: k for k, v in CONFIG_TABLES.items()}
DATA_TABLE_TO_PLATFORM = {v: k for k, v in DATA_TABLES.items()}
OPTION_TABLE_TO_PLATFORM = {v: k for k, v in OPTION_TABLES.items()}

LEGACY_CONFIG_COLUMNS = {
    "boss_config": ["id", "debugger", "wait_time", "keywords", "city_code", "industry",
                    "job_type", "experience", "degree", "salary", "scale", "stage",
                    "say_hi", "expected_salary_min", "expected_salary_max", "enable_ai",
                    "send_img_resume", "filter_dead_hr", "dead_status", "created_at",
                    "updated_at", "allow_repeat_chat", "repeat_chat_messages"],
    "liepin_config": ["id", "keywords", "city", "salary_code", "created_at", "updated_at"],
    "job51_config": ["id", "keywords", "job_area", "salary", "created_at", "updated_at"],
    "zhilian_config": ["id", "keywords", "city_code", "salary", "created_at", "updated_at"],
}

LEGACY_DATA_COLUMNS = {
    "boss_data": ["id", "encrypt_id", "encrypt_user_id", "company_name", "job_name",
                  "salary", "location", "experience", "degree", "hr_name", "hr_position",
                  "hr_active_status", "delivery_status", "job_description", "job_url",
                  "recruitment_status", "company_address", "industry", "introduce",
                  "financing_stage", "company_scale", "created_at", "updated_at"],
    "liepin_data": ["job_id", "job_title", "job_link", "job_salary_text", "job_area",
                    "job_edu_req", "job_exp_req", "job_publish_time", "comp_id",
                    "comp_name", "comp_industry", "comp_scale", "hr_id", "hr_name",
                    "hr_title", "hr_im_id", "create_time", "update_time", "delivered"],
    "job51_data": ["job_id", "job_title", "job_link", "job_salary_text", "job_area",
                   "job_edu_req", "job_exp_req", "job_publish_time", "comp_id",
                   "comp_name", "comp_industry", "comp_scale", "hr_id", "hr_name",
                   "hr_title", "delivered", "create_time", "update_time"],
    "zhilian_data": ["id", "job_id", "job_title", "job_link", "salary", "location",
                     "experience", "degree", "company_name", "delivery_status",
                     "create_time", "update_time"],
}

LEGACY_OPTION_COLUMNS = ["id", "type", "name", "code", "created_at", "updated_at", "sort_order"]

# legacy column -> canonical column in the unified `jobs` table
FIELD_MAP = {
    "job_name": "job_name", "job_title": "job_name",
    "company_name": "company_name", "comp_name": "company_name",
    "salary": "salary", "job_salary_text": "salary",
    "location": "location", "job_area": "location",
    "experience": "experience", "job_exp_req": "experience",
    "degree": "degree", "job_edu_req": "degree",
    "job_link": "job_link", "job_url": "job_link",
    "hr_name": "hr_name",
    "hr_position": "hr_position", "hr_title": "hr_position",
    "delivery_status": "delivery_status", "delivered": "delivery_status",
    "job_id": "job_key", "encrypt_id": "job_key",
}

# canonical column -> preferred legacy alias when rendering back
CANONICAL_TO_LEGACY = {
    "job_name": "job_name", "company_name": "company_name", "salary": "salary",
    "location": "location", "experience": "experience", "degree": "degree",
    "job_link": "job_link", "hr_name": "hr_name", "hr_position": "hr_position",
    "delivery_status": "delivery_status", "job_key": "job_id",
}
