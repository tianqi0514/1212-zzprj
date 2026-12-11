"""
Global Variable Dictionary: seed variables (>= 90), CRUD, deterministic & fuzzy alias resolution,
proposed variable lifecycle, and context-relevant variable selection for LLM prompts.
"""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from db import utc_now
from knowledge_schema import normalize_fullwidth, normalize_unit

# 95 seed variables covering general planning, building geometry, education, elderly care,
# healthcare, research, MEP/energy/structure/fire, investment/cost/schedule, and governance.
SEED_VARIABLES: List[Dict[str, Any]] = [
    # --- 1. Site & General Planning (总平面与规划指标) ---
    {"id": "land_area_m2", "name_zh": "总用地面积", "aliases": ["用地面积", "建设用地面积", "规划用地面积", "建设用地", "总用地", "占地面积", "使用权面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [100, 10000000], "description": "项目建设用地红线内总面积"},
    {"id": "net_land_area_m2", "name_zh": "净用地面积", "aliases": ["可建设用地面积", "净建设用地"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [100, 10000000]},
    {"id": "gfa_m2", "name_zh": "总建筑面积", "aliases": ["建筑面积", "新建总建筑面积", "总的建筑面积", "校舍建筑面积", "总建面", "综合建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [10, 5000000]},
    {"id": "above_gfa_m2", "name_zh": "地上建筑面积", "aliases": ["地上面积", "地上总建筑面积", "地上建面", "计容建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0, 5000000]},
    {"id": "below_gfa_m2", "name_zh": "地下建筑面积", "aliases": ["地下面积", "地下总建筑面积", "地下建面"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0, 3000000]},
    {"id": "new_gfa_m2", "name_zh": "新建总建筑面积", "aliases": ["本次新建建筑面积", "拟新建建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0, 5000000]},
    {"id": "new_above_gfa_m2", "name_zh": "新建地上建筑面积", "aliases": ["新建地上面积", "新建建筑"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0, 5000000]},
    {"id": "retained_gfa_m2", "name_zh": "保留建筑面积", "aliases": ["保留建筑", "现状保留建筑面积", "原有保留建筑"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0, 5000000]},
    {"id": "demolition_area_m2", "name_zh": "拆除建筑面积", "aliases": ["拆除面积", "拆除校内房屋", "原建筑拆除面积", "拆除建筑物面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0, 1000000]},
    {"id": "usable_area_m2", "name_zh": "使用面积", "aliases": ["使用面积合计", "使用面积小计", "净使用面积", "套内使用面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0, 5000000]},
    {"id": "usable_area_ratio", "name_zh": "使用面积系数", "aliases": ["使用系数", "K值", "平面系数", "平均使用面积系数"], "unit": "", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.2, 1.0]},
    {"id": "footprint_area_m2", "name_zh": "建筑基底面积", "aliases": ["基底占地面积", "建筑占地面积", "基底面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [0, 2000000]},
    {"id": "far", "name_zh": "容积率", "aliases": ["地上容积率", "综合容积率", "地块容积率"], "unit": "", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [0.05, 15.0]},
    {"id": "building_density", "name_zh": "建筑密度", "aliases": ["建筑覆盖率", "基底密度"], "unit": "%", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [1, 85]},
    {"id": "green_rate", "name_zh": "绿地率", "aliases": ["绿化率", "绿地覆盖率"], "unit": "%", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [0, 80]},
    {"id": "green_area_m2", "name_zh": "绿地面积", "aliases": ["绿化用地面积", "集中绿地面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [0, 5000000]},
    {"id": "building_height_m", "name_zh": "建筑高度", "aliases": ["控高", "檐口高度", "建筑总高度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [2, 600]},
    {"id": "building_floors", "name_zh": "建筑层数", "aliases": ["地上层数", "主要教学用房层数", "楼层数"], "unit": "层", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [1, 120]},
    {"id": "floor_height_m", "name_zh": "建筑层高", "aliases": ["层高", "标准层层高"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [2.0, 20.0]},
    {"id": "net_height_m", "name_zh": "室内净高", "aliases": ["净高", "最小净高", "最低处净高", "梁底净高"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [1.8, 25.0]},
    {"id": "corridor_width_m", "name_zh": "走道净宽", "aliases": ["走廊宽度", "内走道净宽度", "单侧走道净宽", "外廊净宽", "走道宽度", "疏散走道宽度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.9, 10.0]},
    {"id": "stair_width_m", "name_zh": "楼梯梯段净宽", "aliases": ["梯段宽度", "楼梯宽度", "疏散楼梯净宽"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.8, 6.0]},
    {"id": "stair_step_width_m", "name_zh": "楼梯踏步宽度", "aliases": ["踏步宽度", "踏面宽度", "踏步最小宽度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.2, 0.5]},
    {"id": "stair_step_height_m", "name_zh": "楼梯踏步高度", "aliases": ["踏步高度", "踢面高度", "踏步最大高度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.1, 0.25]},
    {"id": "stair_steps_per_flight", "name_zh": "梯段踏步级数", "aliases": ["踏步级数", "每梯段踏步数"], "unit": "级", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [1, 30]},
    {"id": "railing_height_m", "name_zh": "防护栏杆高度", "aliases": ["栏杆高度", "扶手高度", "临空栏杆高度", "外廊栏杆高度", "防护高度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.5, 2.0]},
    {"id": "railing_bar_gap_m", "name_zh": "栏杆垂直杆件净距", "aliases": ["杆件净间距", "镂空处净距", "楼梯井净宽"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.05, 0.5]},
    {"id": "door_width_m", "name_zh": "门净通行宽度", "aliases": ["疏散门净宽", "门净宽", "出入口净通行宽度", "门洞宽度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.6, 5.0]},
    {"id": "window_sill_height_m", "name_zh": "窗台高度", "aliases": ["临空窗台高度", "窗台净高", "采光窗窗台高度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.3, 2.5]},
    {"id": "sunshine_hours_h", "name_zh": "日照时数", "aliases": ["冬至日满窗日照", "日照时间", "满窗日照"], "unit": "h", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [0.5, 8.0]},
    {"id": "building_spacing_m", "name_zh": "建筑间距", "aliases": ["日照间距", "教学用房外窗间距", "防火间距"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [3.0, 200.0]},
    {"id": "road_width_m", "name_zh": "基地道路宽度", "aliases": ["道路宽度", "单车道路宽", "双车道路宽", "校园道路宽度", "消防车道宽度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [1.0, 30.0]},
    {"id": "fire_lane_width_m", "name_zh": "消防车道宽度", "aliases": ["环形消防车道宽度", "消防车道净宽"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "消防"], "valid_range": [3.5, 12.0]},
    {"id": "slope_pct", "name_zh": "场地/道路坡度", "aliases": ["地面坡度", "纵坡", "道路纵坡", "屋面排水坡度", "找坡坡度"], "unit": "%", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [0.1, 25.0]},
    {"id": "ramp_slope_ratio", "name_zh": "坡道坡度", "aliases": ["无障碍坡道坡度", "走道坡道坡度"], "unit": "", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0.02, 0.25]},
    {"id": "parking_spaces", "name_zh": "机动车停车位", "aliases": ["停车位", "人防停车位", "配建停车位", "车位数", "人防平时可容纳停车", "人防平时可容纳停车位"], "unit": "辆", "value_type": "number", "domain_tags": ["通用", "总图", "人防"], "valid_range": [0, 50000]},
    {"id": "bike_parking_spaces", "name_zh": "非机动车停车位", "aliases": ["自行车停车位", "非机动车位"], "unit": "辆", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [0, 50000]},
    {"id": "area_per_parking_space", "name_zh": "单车位汽车库建筑面积指标", "aliases": ["车库单车位面积", "汽车库建筑面积指标"], "unit": "m²/辆", "value_type": "number", "domain_tags": ["通用", "总图"], "valid_range": [20, 60]},
    {"id": "elevator_count", "name_zh": "电梯台数", "aliases": ["客梯台数", "电梯数量"], "unit": "台", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [1, 50]},
    {"id": "civil_defense_area_m2", "name_zh": "人防工程建筑面积", "aliases": ["人防面积", "配建人防面积", "防空地下室面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "人防"], "valid_range": [0, 500000]},
    {"id": "civil_defense_ratio", "name_zh": "人防面积配建比例", "aliases": ["人防工程面积指标", "人防配建比例"], "unit": "%", "value_type": "number", "domain_tags": ["通用", "人防"], "valid_range": [1, 20]},
    {"id": "equipment_room_area_m2", "name_zh": "设备用房面积", "aliases": ["设备机房面积", "设备用房需求面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [0, 200000]},
    {"id": "equipment_room_ratio", "name_zh": "设备用房占总建面比例", "aliases": ["设备机房占比", "设备用房比例"], "unit": "%", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [1, 20]},
    {"id": "service_radius_m", "name_zh": "服务半径", "aliases": ["小学服务半径", "中学服务半径", "公共厕所服务半径", "辐射半径"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "教育设施"], "valid_range": [20, 10000]},

    # --- 2. Education Domain (教育设施) ---
    {"id": "class_count", "name_zh": "教学班数", "aliases": ["班数", "班级数", "班级", "办学规模", "规划班数", "学校规模"], "unit": "班", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [1, 200]},
    {"id": "existing_class_count", "name_zh": "现状教学班数", "aliases": ["现有班数", "周边现状初中学位班数", "现状班数"], "unit": "班", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [0, 200]},
    {"id": "required_class_count", "name_zh": "测算应配教学班数", "aliases": ["应配班数", "应配置教学班"], "unit": "班", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [1, 500]},
    {"id": "students_per_class", "name_zh": "班额", "aliases": ["每班人数", "每班学生数", "班额上限"], "unit": "人/班", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [15, 60]},
    {"id": "student_count", "name_zh": "学生人数", "aliases": ["招生人数", "在校生", "学位", "学生总数", "学位数", "规划招生人数"], "unit": "人", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [10, 30000]},
    {"id": "existing_student_count", "name_zh": "现状在校生数", "aliases": ["现状学生数", "现有在校生"], "unit": "人", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [0, 30000]},
    {"id": "staff_count", "name_zh": "教职工人数", "aliases": ["教职工", "教职工总数", "教职工编制", "教职工编制定额", "教师人数"], "unit": "人", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [1, 10000]},
    {"id": "existing_staff_count", "name_zh": "现状教职工人数", "aliases": ["现有教职工"], "unit": "人", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [0, 10000]},
    {"id": "teachers_per_class", "name_zh": "每班配教师数", "aliases": ["班师比", "每班教师编制"], "unit": "人/班", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [1.0, 5.0]},
    {"id": "workers_per_class", "name_zh": "每班配职工数", "aliases": ["每班职员数"], "unit": "人/班", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [0.1, 2.0]},
    {"id": "staff_per_class", "name_zh": "每班配置教职工数", "aliases": ["每班教职工定额"], "unit": "人/班", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [1.0, 6.0]},
    {"id": "households", "name_zh": "居住区户数", "aliases": ["户数", "周边居住区总户数", "总户数"], "unit": "户", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [1, 500000]},
    {"id": "persons_per_household", "name_zh": "户均人口", "aliases": ["平均每户人口", "每户人口"], "unit": "人/户", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [1.5, 4.5]},
    {"id": "service_population", "name_zh": "服务人口", "aliases": ["居住区总人口", "常住人口", "居民数量", "覆盖人口"], "unit": "人", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [100, 5000000]},
    {"id": "seats_per_1000", "name_zh": "千人学位指标", "aliases": ["千人指标", "每千人学位数"], "unit": "座/千人", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [5, 150]},
    {"id": "school_age_pop_ratio", "name_zh": "学龄人口占比", "aliases": ["学段人口占比", "占居住人口比例"], "unit": "%", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [0.5, 20.0]},
    {"id": "seat_demand", "name_zh": "测算学位需求", "aliases": ["学位需求", "应配置学位"], "unit": "个", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [10, 50000]},
    {"id": "seat_gap", "name_zh": "学位缺口/新增学位", "aliases": ["学位缺口", "增加学位", "新增学位数"], "unit": "个", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [0, 50000]},
    {"id": "parking_per_100_staff", "name_zh": "每百教职工停车配建指标", "aliases": ["百名教职工车位指标"], "unit": "辆/百人", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [5, 60]},
    {"id": "land_per_student_m2", "name_zh": "生均用地面积", "aliases": ["生均建设用地面积", "生均占地面积"], "unit": "m²/生", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [5, 100]},
    {"id": "gfa_per_student_m2", "name_zh": "生均建筑面积", "aliases": ["生均面积", "生均校舍建筑面积"], "unit": "m²/生", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [2, 40]},
    {"id": "green_per_student_m2", "name_zh": "生均绿地面积", "aliases": ["生均集中绿地面积"], "unit": "m²/生", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [0.5, 20]},
    {"id": "teaching_room_area_m2", "name_zh": "教学及教学辅助用房面积", "aliases": ["主要教学用房面积", "主要教学用房", "教学用房使用面积", "教学及教学辅助用房使用面积", "应建教学用房"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [50, 200000]},
    {"id": "office_room_area_m2", "name_zh": "办公及管理用房面积", "aliases": ["办公及管理用房", "办公用房使用面积", "行政办公用房面积"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [10, 100000]},
    {"id": "living_service_area_m2", "name_zh": "生活服务用房面积", "aliases": ["生活服务用房", "生活用房使用面积", "生活用房面积"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [10, 100000]},
    {"id": "sports_field_area_m2", "name_zh": "体育运动场地面积", "aliases": ["体育用地", "运动场地面积", "室外运动场面积"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [100, 100000]},
    {"id": "classroom_area_per_student_m2", "name_zh": "教学用房每座使用面积指标", "aliases": ["教室人均使用面积", "主要教学用房使用面积指标"], "unit": "m²/座", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [0.5, 6.0]},
    {"id": "standard_gfa_m2", "name_zh": "标准应设建筑面积合计", "aliases": ["标准建筑面积合计", "应建建筑面积合计", "建筑面积合计", "应设建筑面积合计"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [100, 500000]},
    {"id": "standard_green_area_m2", "name_zh": "标准应设绿化用地面积", "aliases": ["标准绿化用地", "应设绿化用地面积", "绿化用地"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [50, 500000]},
    {"id": "standard_land_area_ha", "name_zh": "标准应设建设用地面积", "aliases": ["建设用地标准合计", "标准用地合计", "建设用地合计"], "unit": "ha", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [0.1, 200]},
    {"id": "total_demand_gfa_m2", "name_zh": "功能用房总需求建筑面积", "aliases": ["总需求建筑面积", "各功能用房共需要建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [100, 500000]},
    {"id": "new_demand_gfa_m2", "name_zh": "应新建建筑面积需求", "aliases": ["尚需新建建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施", "通用"], "valid_range": [0, 500000]},

    # --- 3. Elderly Care / Healthcare / Research (养老/医疗/科研等通用扩展) ---
    {"id": "bed_count", "name_zh": "床位规模", "aliases": ["床位数", "养护床位数", "病床数"], "unit": "床", "value_type": "number", "domain_tags": ["养老服务设施", "医疗卫生设施"], "valid_range": [10, 10000]},
    {"id": "beds_per_1000_elderly", "name_zh": "每千老年人口养护床位数", "aliases": ["千名老人床位指标"], "unit": "张/千人", "value_type": "number", "domain_tags": ["养老服务设施"], "valid_range": [5, 100]},
    {"id": "gfa_per_bed_m2", "name_zh": "床均综合建筑面积指标", "aliases": ["每床建筑面积", "房屋综合建筑面积指标", "综合建筑面积指标", "建筑面积指标"], "unit": "m²/床", "value_type": "number", "domain_tags": ["养老服务设施", "医疗卫生设施"], "valid_range": [15, 200]},
    {"id": "usable_area_per_bed_m2", "name_zh": "床均使用面积指标", "aliases": ["使用面积指标(m²/床)", "每床使用面积", "使用面积指标", "每床使用面积指标"], "unit": "m²/床", "value_type": "number", "domain_tags": ["养老服务设施", "医疗卫生设施"], "valid_range": [0.01, 100]},
    {"id": "care_unit_beds", "name_zh": "单个养护单元床位数", "aliases": ["养护单元床位数"], "unit": "床", "value_type": "number", "domain_tags": ["养老服务设施"], "valid_range": [10, 120]},
    {"id": "elderly_room_ratio", "name_zh": "老年人用房占总建面比例", "aliases": ["直接用于老年人用房比例"], "unit": "%", "value_type": "number", "domain_tags": ["养老服务设施"], "valid_range": [40, 95]},
    {"id": "outdoor_activity_area_m2", "name_zh": "室外活动场地面积", "aliases": ["室外活动、衣物晾晒等用地"], "unit": "m²", "value_type": "number", "domain_tags": ["养老服务设施", "通用"], "valid_range": [50, 50000]},
    {"id": "research_room_area_m2", "name_zh": "科研用房面积", "aliases": ["科研建筑面积", "实验室用房面积"], "unit": "m²", "value_type": "number", "domain_tags": ["高校科研"], "valid_range": [50, 500000]},

    # --- 4. Structure, MEP, Energy & Fire (结构/给排水/暖通/电气/节能/消防) ---
    {"id": "seismic_intensity", "name_zh": "抗震设防烈度", "aliases": ["设防烈度", "抗震烈度"], "unit": "度", "value_type": "number", "domain_tags": ["通用", "结构"], "valid_range": [6, 9]},
    {"id": "design_service_life_yr", "name_zh": "设计使用年限", "aliases": ["结构设计使用年限", "设计年限"], "unit": "年", "value_type": "number", "domain_tags": ["通用", "结构"], "valid_range": [5, 100]},
    {"id": "live_load_kn_m2", "name_zh": "楼面活荷载标准值", "aliases": ["活荷载标准值", "楼面均布活荷载"], "unit": "kN/m²", "value_type": "number", "domain_tags": ["通用", "结构"], "valid_range": [0.5, 25.0]},
    {"id": "railing_horizontal_load_kn_m", "name_zh": "栏杆最小水平推力", "aliases": ["栏杆顶部水平荷载", "防护栏杆水平推力"], "unit": "kN/m", "value_type": "number", "domain_tags": ["通用", "结构", "建筑"], "valid_range": [0.5, 5.0]},
    {"id": "water_daily_max_m3", "name_zh": "最高日用水量", "aliases": ["最大日用水量", "日用水量"], "unit": "m³/d", "value_type": "number", "domain_tags": ["通用", "给排水"], "valid_range": [1, 100000]},
    {"id": "water_quota_l_person_d", "name_zh": "生活用水定额", "aliases": ["用水定额", "人均日用水定额"], "unit": "L/(人·d)", "value_type": "number", "domain_tags": ["通用", "给排水"], "valid_range": [5, 500]},
    {"id": "rainwater_storage_m3", "name_zh": "雨水调蓄容积", "aliases": ["雨水调蓄池有效容积"], "unit": "m³", "value_type": "number", "domain_tags": ["通用", "给排水"], "valid_range": [5, 50000]},
    {"id": "power_load_kw", "name_zh": "用电计算负荷", "aliases": ["总计算负荷", "计算负荷", "用电负荷"], "unit": "kW", "value_type": "number", "domain_tags": ["通用", "电气"], "valid_range": [10, 500000]},
    {"id": "transformer_kva", "name_zh": "变压器容量", "aliases": ["干式变压器容量", "配电变压器容量"], "unit": "kVA", "value_type": "number", "domain_tags": ["通用", "电气"], "valid_range": [50, 100000]},
    {"id": "lighting_lpd_w_m2", "name_zh": "照明功率密度LPD", "aliases": ["照明功率密度", "LPD"], "unit": "W/m²", "value_type": "number", "domain_tags": ["通用", "电气", "节能"], "valid_range": [1, 30]},
    {"id": "illuminance_lx", "name_zh": "照度标准值", "aliases": ["平均照度", "维持平均照度"], "unit": "lx", "value_type": "number", "domain_tags": ["通用", "电气"], "valid_range": [10, 2000]},
    {"id": "chiller_cop", "name_zh": "冷水机组能效比COP", "aliases": ["COP", "性能系数", "IPLV", "SCOP"], "unit": "", "value_type": "number", "domain_tags": ["通用", "暖通", "节能"], "valid_range": [1.5, 12.0]},
    {"id": "heat_transfer_k_wall", "name_zh": "外墙传热系数", "aliases": ["外墙K值", "传热系数"], "unit": "W/(m²·K)", "value_type": "number", "domain_tags": ["通用", "节能"], "valid_range": [0.1, 3.0]},
    {"id": "heat_transfer_k_roof", "name_zh": "屋面传热系数", "aliases": ["屋面K值"], "unit": "W/(m²·K)", "value_type": "number", "domain_tags": ["通用", "节能"], "valid_range": [0.1, 2.0]},
    {"id": "heat_transfer_k_window", "name_zh": "外窗传热系数", "aliases": ["外窗K值"], "unit": "W/(m²·K)", "value_type": "number", "domain_tags": ["通用", "节能"], "valid_range": [0.5, 4.0]},
    {"id": "window_wall_ratio", "name_zh": "窗墙面积比", "aliases": ["窗墙比"], "unit": "", "value_type": "number", "domain_tags": ["通用", "节能"], "valid_range": [0.05, 0.9]},
    {"id": "shape_coefficient", "name_zh": "建筑体形系数", "aliases": ["体形系数"], "unit": "", "value_type": "number", "domain_tags": ["通用", "节能"], "valid_range": [0.1, 1.0]},
    {"id": "evac_width_per_100_m", "name_zh": "每100人疏散净宽度", "aliases": ["百人疏散宽度", "安全出口每100人净宽度"], "unit": "m", "value_type": "number", "domain_tags": ["通用", "消防"], "valid_range": [0.5, 2.5]},

    # --- 5. Investment, Cost & Schedule (投资估算与工期) ---
    {"id": "investment_wan", "name_zh": "项目总投资", "aliases": ["总投资", "估算总投资", "总投资额"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "投资"], "valid_range": [10, 50000000]},
    {"id": "engineering_cost_wan", "name_zh": "工程费用", "aliases": ["建安工程费", "工程费", "第一部分工程费用"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "投资"], "valid_range": [5, 50000000]},
    {"id": "other_cost_wan", "name_zh": "工程建设其他费", "aliases": ["二类费", "工程建设其他费用"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "投资"], "valid_range": [0, 10000000]},
    {"id": "reserve_cost_wan", "name_zh": "预备费", "aliases": ["基本预备费"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "投资"], "valid_range": [0, 5000000]},
    {"id": "unit_cost_yuan_m2", "name_zh": "单方造价", "aliases": ["单位造价", "平米造价"], "unit": "元/m²", "value_type": "number", "domain_tags": ["通用", "投资"], "valid_range": [500, 100000]},
    {"id": "construction_period_months", "name_zh": "建设工期", "aliases": ["工期", "总工期", "建设进度"], "unit": "月", "value_type": "number", "domain_tags": ["通用", "进度"], "valid_range": [1, 180]},

    # --- 6. Governance & Approval Deadlines (核准备案程序) ---
    {"id": "approval_deadline_workdays", "name_zh": "核准/审批办理时限", "aliases": ["审查时限", "转送时限", "评估时限", "办理时限", "核准期限"], "unit": "工作日", "value_type": "number", "domain_tags": ["通用", "程序"], "valid_range": [1, 120]},
    {"id": "approval_validity_yr", "name_zh": "核准文件有效期", "aliases": ["开工有效期", "延期期限"], "unit": "年", "value_type": "number", "domain_tags": ["通用", "程序"], "valid_range": [0.5, 10]},
    {"id": "penalty_ratio_permille", "name_zh": "违规企业罚款比例", "aliases": ["项目总投资额罚款比例"], "unit": "‰", "value_type": "number", "domain_tags": ["通用", "程序"], "valid_range": [0.1, 100]},
    {"id": "penalty_person_wan", "name_zh": "责任人员/企业定额罚款", "aliases": ["罚款金额"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "程序"], "valid_range": [0.1, 1000]},
    # Sub-building / ancillary functional room area & cost fee variables (prevent over-generalizing into gfa_m2)
    {"id": "garage_gfa_m2", "name_zh": "汽车库建筑面积", "aliases": ["地下车库建筑面积", "停车库建筑面积", "机动车库面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [50, 500000]},
    {"id": "bike_parking_gfa_m2", "name_zh": "非机动车库建筑面积", "aliases": ["自行车库建筑面积", "电动车摩托车库建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [10, 50000]},
    {"id": "canteen_gfa_m2", "name_zh": "食堂建筑面积", "aliases": ["食堂使用面积", "餐厅建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [20, 50000]},
    {"id": "guard_room_gfa_m2", "name_zh": "警卫用房建筑面积", "aliases": ["门卫室面积", "警卫室建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "机关办公"], "valid_range": [5, 5000]},
    {"id": "student_dorm_area_m2", "name_zh": "学生宿舍面积", "aliases": ["学生宿舍使用面积", "学生宿舍建筑面积"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [50, 200000]},
    {"id": "staff_dorm_area_m2", "name_zh": "教工宿舍面积", "aliases": ["教工单身宿舍使用面积", "教师宿舍面积"], "unit": "m²", "value_type": "number", "domain_tags": ["教育设施"], "valid_range": [20, 100000]},
    {"id": "equipment_room_area_m2", "name_zh": "设备用房建筑面积", "aliases": ["设备用房面积", "机房面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [20, 100000]},
    {"id": "civil_defense_area_m2", "name_zh": "人防工程建筑面积", "aliases": ["应建人防面积", "防空地下室面积"], "unit": "m²", "value_type": "number", "domain_tags": ["通用", "建筑"], "valid_range": [50, 200000]},
    {"id": "total_budget_wan", "name_zh": "工程总概算", "aliases": ["项目总概算", "工程概算投资"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "经济"], "valid_range": [1, 10000000]},
    {"id": "project_management_fee_wan", "name_zh": "项目建设管理费", "aliases": ["建设单位管理费", "建设管理费总额控制数"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "经济"], "valid_range": [0.1, 500000]},
    {"id": "bid_amount_wan", "name_zh": "中标金额", "aliases": ["招标中标金额", "中标价"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "经济"], "valid_range": [1, 10000000]},
    {"id": "agency_fee_wan", "name_zh": "招标代理服务费", "aliases": ["招标代理费"], "unit": "万元", "value_type": "number", "domain_tags": ["通用", "经济"], "valid_range": [0.05, 50000]},
]


def seed_variables(conn: sqlite3.Connection) -> int:
    """Idempotently insert all seed variables without overwriting user edits."""
    now = utc_now()
    inserted = 0
    for v in SEED_VARIABLES:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO variables (
                id, name_zh, aliases_json, unit, value_type, domain_tags_json,
                valid_range_json, description, status, created_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', 'system', ?)
            """,
            (
                v["id"],
                v["name_zh"],
                json.dumps(v.get("aliases") or [], ensure_ascii=False),
                v.get("unit") or "",
                v.get("value_type") or "number",
                json.dumps(v.get("domain_tags") or [], ensure_ascii=False),
                json.dumps(v.get("valid_range"), ensure_ascii=False) if v.get("valid_range") is not None else "null",
                v.get("description") or "",
                now,
            ),
        )
        if cur.rowcount:
            inserted += 1
    return inserted


def _norm_label(s: str) -> str:
    t = normalize_fullwidth(str(s or "")).strip().lower()
    t = re.sub(r"[\s_\-—()（）\[\]【】《》:：,，、.。·/]+", "", t)
    return t


def format_variable_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    return {
        "id": d["id"],
        "name_zh": d["name_zh"],
        "aliases": json.loads(d.get("aliases_json") or "[]"),
        "unit": d.get("unit") or "",
        "value_type": d.get("value_type") or "number",
        "domain_tags": json.loads(d.get("domain_tags_json") or "[]"),
        "valid_range": json.loads(d.get("valid_range_json") or "null") if d.get("valid_range_json") else None,
        "description": d.get("description") or "",
        "status": d.get("status") or "active",
        "created_by": d.get("created_by") or "system",
        "updated_at": d.get("updated_at") or "",
    }


def list_variables(
    conn: sqlite3.Connection,
    q: str = "",
    status: str = "",
    domain: str = "",
) -> Dict[str, Any]:
    rows = conn.execute("SELECT * FROM variables ORDER BY status ASC, id ASC").fetchall()
    all_items = [format_variable_row(r) for r in rows]
    active_items = [x for x in all_items if x["status"] == "active"]

    # Attach top-1 suggested merge target for each proposed variable to help admins clean up quickly
    active_labels = [
        (x["id"], x["name_zh"], normalize_unit(x.get("unit") or ""), [_norm_label(x["name_zh"]), *(_norm_label(a) for a in (x.get("aliases") or []))])
        for x in active_items
    ]
    for x in all_items:
        if x["status"] != "proposed":
            continue
        nx = _norm_label(x["name_zh"])
        ux = normalize_unit(x.get("unit") or "")
        best_id, best_name, best_sc = "", "", 0.0
        for aid, aname, aunit, albs in active_labels:
            if ux and aunit and ux != aunit:
                continue
            for alb in albs:
                if not alb or not nx:
                    continue
                if nx == alb:
                    sc = 1.0
                elif nx in alb or alb in nx:
                    sc = 0.72 + 0.2 * (min(len(nx), len(alb)) / max(len(nx), len(alb), 1))
                else:
                    sc = difflib.SequenceMatcher(None, nx, alb).ratio()
                if sc > best_sc:
                    best_sc, best_id, best_name = sc, aid, aname
        if best_sc >= 0.62 and best_id:
            x["suggested_merge_id"] = best_id
            x["suggested_merge_name"] = best_name
            x["suggested_merge_score"] = round(best_sc, 2)

    items = all_items
    ql = (q or "").strip().lower()
    if status and status != "all":
        items = [x for x in items if x["status"] == status]
    if domain and domain != "all":
        items = [x for x in items if domain in (x.get("domain_tags") or [])]
    if ql:
        items = [
            x for x in items
            if ql in x["id"].lower()
            or ql in x["name_zh"].lower()
            or any(ql in str(a).lower() for a in x["aliases"])
            or ql in x["description"].lower()
        ]
    return {"total": len(items), "items": items}


def save_variable(conn: sqlite3.Connection, body: Dict[str, Any], actor: str = "admin") -> Dict[str, Any]:
    vid = re.sub(r"[^a-zA-Z0-9_]", "_", str(body.get("id") or "").strip()).strip("_").lower()
    name_zh = str(body.get("name_zh") or "").strip()
    if not vid:
        raise ValueError("变量 id 不能为空")
    if not name_zh:
        raise ValueError("变量中文名 name_zh 不能为空")
    aliases = body.get("aliases") or []
    if isinstance(aliases, str):
        aliases = [x.strip() for x in re.split(r"[,，、;\n]+", aliases) if x.strip()]
    aliases = list(dict.fromkeys(str(x).strip() for x in aliases if str(x).strip()))
    unit = normalize_unit(str(body.get("unit") or ""))
    value_type = str(body.get("value_type") or "number").strip() or "number"
    domain_tags = body.get("domain_tags") or []
    if isinstance(domain_tags, str):
        domain_tags = [x.strip() for x in re.split(r"[,，、;]+", domain_tags) if x.strip()]
    valid_range = body.get("valid_range")
    if valid_range is not None:
        if not (isinstance(valid_range, list) and len(valid_range) == 2):
            raise ValueError("valid_range 必须为长度为 2 的数组 [min, max]")
    desc = str(body.get("description") or "").strip()
    status = str(body.get("status") or "active").strip()
    if status not in ("active", "proposed", "deprecated"):
        status = "active"
    now = utc_now()
    existing = conn.execute("SELECT id, created_by FROM variables WHERE id=?", (vid,)).fetchone()
    with conn:
        if existing:
            conn.execute(
                """
                UPDATE variables
                SET name_zh=?, aliases_json=?, unit=?, value_type=?, domain_tags_json=?,
                    valid_range_json=?, description=?, status=?, updated_at=?
                WHERE id=?
                """,
                (
                    name_zh,
                    json.dumps(aliases, ensure_ascii=False),
                    unit,
                    value_type,
                    json.dumps(domain_tags, ensure_ascii=False),
                    json.dumps(valid_range, ensure_ascii=False) if valid_range is not None else "null",
                    desc,
                    status,
                    now,
                    vid,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO variables (
                    id, name_zh, aliases_json, unit, value_type, domain_tags_json,
                    valid_range_json, description, status, created_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid,
                    name_zh,
                    json.dumps(aliases, ensure_ascii=False),
                    unit,
                    value_type,
                    json.dumps(domain_tags, ensure_ascii=False),
                    json.dumps(valid_range, ensure_ascii=False) if valid_range is not None else "null",
                    desc,
                    status,
                    actor,
                    now,
                ),
            )
    row = conn.execute("SELECT * FROM variables WHERE id=?", (vid,)).fetchone()
    return {"ok": True, "variable": format_variable_row(row)}


def delete_variable(conn: sqlite3.Connection, var_id: str) -> Dict[str, Any]:
    row = conn.execute("SELECT id, created_by FROM variables WHERE id=?", (var_id,)).fetchone()
    if not row:
        raise ValueError("变量不存在")
    if row["created_by"] == "system":
        raise ValueError("系统内置变量不可删除，可标记停用或编辑别名")
    with conn:
        conn.execute("DELETE FROM variables WHERE id=?", (var_id,))
    return {"ok": True, "id": var_id}


def batch_delete_variables(conn: sqlite3.Connection, var_ids: Sequence[str]) -> Dict[str, Any]:
    """Delete multiple non-system (typically proposed) variables in one transaction."""
    clean_ids = [str(v).strip() for v in (var_ids or []) if str(v).strip()]
    if not clean_ids:
        return {"ok": True, "deleted": 0, "skipped_system": []}
    deleted = 0
    skipped_system: List[str] = []
    with conn:
        for vid in clean_ids:
            row = conn.execute("SELECT id, created_by FROM variables WHERE id=?", (vid,)).fetchone()
            if not row:
                continue
            if row["created_by"] == "system":
                skipped_system.append(vid)
                continue
            conn.execute("DELETE FROM variables WHERE id=?", (vid,))
            deleted += 1
    return {"ok": True, "deleted": deleted, "skipped_system": skipped_system}


_QUALITATIVE_NOISE_VERBS = ("严禁", "不得", "禁止", "禁建", "应设", "不应", "必须", "可以", "宜设", "不宜")
_SUB_ROOM_QUALIFIERS = (
    "汽车库", "车库", "自行车", "摩托车", "电动车", "食堂", "餐厅", "警卫", "门卫",
    "宿舍", "卫生间", "厕所", "图书", "阅览", "设备用房", "人防", "门厅", "会议",
    "培训", "实验室", "感染", "病房", "便民", "预防保健", "办公室", "办公用房", "教学用房",
)
_GENERIC_TOTAL_VARS = {"gfa_m2", "above_gfa_m2", "below_gfa_m2", "usable_area_m2", "living_service_area_m2"}


def is_valid_proposed_variable(var_id: str, name_zh: str, unit: str = "", has_numeric: bool = True) -> bool:
    """Admission gate blocking qualitative prose clauses and English-only slugs from polluting `variables`."""
    nz = str(name_zh or "").strip()
    u = normalize_unit(unit)
    # Must contain at least 2 Chinese characters (blocks English placeholders like 'guard_personnel' / 'books_per_m2')
    cjk_count = len(re.findall(r"[\u4e00-\u9fff]", nz))
    if cjk_count < 2:
        return False
    # Block qualitative/boolean sentence rules with no unit and no numeric value
    if not has_numeric and not u:
        return False
    if not u and any(v in nz for v in _QUALITATIVE_NOISE_VERBS):
        return False
    if len(nz) > 18 and any(v in nz for v in _QUALITATIVE_NOISE_VERBS):
        return False
    return True


def _stem_var_id(vid: str) -> str:
    """Strip common unit/qualifier suffixes to detect twin proposed variables like bike_parking_area_m2 vs area_per_bike_parking."""
    s = re.sub(r"_(m2|sqm|pct|percent|wan|yuan|count|num|ratio|m|mm|cm|km|yr|day|days|c|l|kw|kva)$", "", vid.lower())
    toks = sorted(t for t in s.split("_") if t and t not in ("per", "of", "the", "max", "min", "limit", "index", "indicator"))
    return "_".join(toks)


def merge_proposed_variable(conn: sqlite3.Connection, proposed_id: str, target_id: str) -> Dict[str, Any]:
    """Merge a proposed variable into an active canonical variable, updating aliases and knowledge_units."""
    if not proposed_id or not target_id or proposed_id == target_id:
        raise ValueError("源变量与目标变量必须不同且非空")
    src = conn.execute("SELECT * FROM variables WHERE id=?", (proposed_id,)).fetchone()
    tgt = conn.execute("SELECT * FROM variables WHERE id=?", (target_id,)).fetchone()
    if not src or not tgt:
        raise ValueError("变量不存在")

    src_d = format_variable_row(src)
    tgt_d = format_variable_row(tgt)
    merged_aliases = list(dict.fromkeys([*tgt_d["aliases"], src_d["name_zh"], *src_d["aliases"]]))
    now = utc_now()
    updated_kus = 0

    with conn:
        conn.execute(
            "UPDATE variables SET aliases_json=?, status='active', updated_at=? WHERE id=?",
            (json.dumps(merged_aliases, ensure_ascii=False), now, target_id),
        )
        # Rewrite references in knowledge_units
        ku_rows = conn.execute(
            "SELECT id, variables_json, payload_json FROM knowledge_units WHERE variables_json LIKE ? OR payload_json LIKE ?",
            (f"%{proposed_id}%", f"%{proposed_id}%"),
        ).fetchall()
        for kr in ku_rows:
            vlist = json.loads(kr["variables_json"] or "[]")
            changed = False
            new_vlist = []
            for v in vlist:
                nv = target_id if v == proposed_id else v
                if nv != v:
                    changed = True
                if nv not in new_vlist:
                    new_vlist.append(nv)
            pl = json.loads(kr["payload_json"] or "{}")
            if isinstance(pl, dict):
                if pl.get("var") == proposed_id:
                    pl["var"] = target_id
                    changed = True
                if pl.get("output_var") == proposed_id:
                    pl["output_var"] = target_id
                    changed = True
                if isinstance(pl.get("inputs"), list):
                    for inp in pl["inputs"]:
                        if isinstance(inp, dict) and inp.get("var") == proposed_id:
                            inp["var"] = target_id
                            changed = True
                if isinstance(pl.get("expr"), str) and proposed_id in pl["expr"]:
                    pl["expr"] = re.sub(rf"\b{re.escape(proposed_id)}\b", target_id, pl["expr"])
                    changed = True
                if isinstance(pl.get("measures"), list):
                    for m in pl["measures"]:
                        if isinstance(m, dict) and m.get("key") == proposed_id:
                            m["key"] = target_id
                            changed = True
                if isinstance(pl.get("cells"), list):
                    for c in pl["cells"]:
                        if isinstance(c, dict) and c.get("measure") == proposed_id:
                            c["measure"] = target_id
                            changed = True
            if changed:
                conn.execute(
                    "UPDATE knowledge_units SET variables_json=?, payload_json=?, updated_at=? WHERE id=?",
                    (json.dumps(new_vlist, ensure_ascii=False), json.dumps(pl, ensure_ascii=False), now, kr["id"]),
                )
                updated_kus += 1
        conn.execute("DELETE FROM variables WHERE id=?", (proposed_id,))

    row = conn.execute("SELECT * FROM variables WHERE id=?", (target_id,)).fetchone()
    return {"ok": True, "merged_from": proposed_id, "target": format_variable_row(row), "updated_units": updated_kus}


# Legacy field key -> global variable ID bridge (Section 7 backward compatibility)
LEGACY_FIELD_KEY_TO_VAR: Dict[str, str] = {
    "land_m2": "land_area_m2",
    "gfa_m2": "gfa_m2",
    "above_m2": "above_gfa_m2",
    "below_m2": "below_gfa_m2",
    "far": "far",
    "density": "building_density",
    "green_rate": "green_rate",
    "investment_wan": "investment_wan",
    "classes": "class_count",
    "students": "student_count",
    "staff": "staff_count",
    "demolition_m2": "demolition_area_m2",
    "research_m2": "research_room_area_m2",
    "power_kw": "power_load_kw",
    "transformer_kva": "transformer_kva",
    "unit_cost_yuan_m2": "unit_cost_yuan_m2",
}


class VariableResolver:
    """In-memory index over the `variables` table for deterministic + fuzzy + optional LLM resolution."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.by_id: Dict[str, Dict[str, Any]] = {}
        self.by_norm: Dict[str, str] = {}
        self.all_labels: List[Tuple[str, str]] = []  # (norm_label, var_id)
        self.reload()

    def reload(self) -> None:
        self.by_id.clear()
        self.by_norm.clear()
        self.all_labels.clear()
        rows = self.conn.execute("SELECT * FROM variables WHERE status IN ('active', 'proposed')").fetchall()
        for r in rows:
            v = format_variable_row(r)
            vid = v["id"]
            self.by_id[vid] = v
            for label in [vid, v["name_zh"], *(v.get("aliases") or [])]:
                nl = _norm_label(label)
                if nl and nl not in self.by_norm:
                    self.by_norm[nl] = vid
                if nl:
                    self.all_labels.append((nl, vid))
        for old_k, new_id in LEGACY_FIELD_KEY_TO_VAR.items():
            if new_id in self.by_id:
                self.by_norm.setdefault(_norm_label(old_k), new_id)

    def resolve_deterministic(self, raw_var: str, title_hint: str = "") -> Optional[str]:
        """Exact ID, legacy key, or normalized alias match."""
        rv = str(raw_var or "").strip()
        if rv in self.by_id:
            return rv
        if rv in LEGACY_FIELD_KEY_TO_VAR and LEGACY_FIELD_KEY_TO_VAR[rv] in self.by_id:
            return LEGACY_FIELD_KEY_TO_VAR[rv]
        for cand in (rv, title_hint):
            nc = _norm_label(cand)
            if not nc:
                continue
            if nc in self.by_norm:
                return self.by_norm[nc]
        return None

    def top_candidates(self, query: str, top_k: int = 15) -> List[Dict[str, Any]]:
        nq = _norm_label(query)
        if not nq:
            return list(self.by_id.values())[:top_k]
        has_sub_room = any(q in str(query or "") for q in _SUB_ROOM_QUALIFIERS)
        best_score: Dict[str, float] = {}
        for nl, vid in self.all_labels:
            if not nl:
                continue
            # Prevent sub-room names like "汽车库建筑面积" from hijacking generic total variables like "gfa_m2" ("建筑面积")!
            if has_sub_room and vid in _GENERIC_TOTAL_VARS and nq != nl:
                continue
            if nq == nl:
                sc = 1.0
            elif nq in nl or nl in nq:
                ratio = min(len(nq), len(nl)) / max(len(nq), len(nl), 1)
                # Require substantial length overlap so a short generic alias cannot hijack a specific phrase
                sc = (0.78 + 0.18 * ratio) if ratio >= 0.65 else (0.55 + 0.22 * ratio)
            else:
                sc = difflib.SequenceMatcher(None, nq, nl).ratio()
            if sc > best_score.get(vid, 0.0):
                best_score[vid] = sc
        ranked = sorted(best_score.items(), key=lambda x: x[1], reverse=True)[:top_k]
        return [{**self.by_id[vid], "_score": round(sc, 3)} for vid, sc in ranked if vid in self.by_id]

    def is_active(self, var_id: str) -> bool:
        return self.by_id.get(str(var_id or ""), {}).get("status") == "active"

    def resolve_active_only(
        self,
        raw_var: str,
        name_zh: str = "",
        unit: str = "",
        fuzzy_threshold: float = 0.80,
    ) -> Optional[str]:
        """Resolve strictly against active dictionary variables without creating proposed entries."""
        hit = self.resolve_deterministic(raw_var, name_zh)
        if hit and self.is_active(hit):
            return hit
        u_norm = normalize_unit(unit)
        for query in (name_zh, raw_var):
            if not query:
                continue
            for c in self.top_candidates(query, top_k=10):
                if c.get("status") != "active":
                    continue
                if c.get("_score", 0.0) < fuzzy_threshold:
                    break
                c_unit = normalize_unit(c.get("unit") or "")
                if not u_norm or not c_unit or u_norm == c_unit:
                    return c["id"]
        return None

    def resolve_or_propose(
        self,
        raw_var: str,
        name_zh: str = "",
        unit: str = "",
        fuzzy_threshold: float = 0.80,
        create_proposed: bool = True,
        has_numeric: bool = True,
        llm_chooser: Any = None,
    ) -> Tuple[str, str]:
        """Resolve variable to canonical ID; return (var_id, match_mode: exact|fuzzy|llm|proposed|anonymous)."""
        hit = self.resolve_deterministic(raw_var, name_zh)
        if hit:
            return hit, "exact"

        u_norm = normalize_unit(unit)
        query = name_zh or raw_var
        cands = self.top_candidates(query, top_k=15)
        if cands and cands[0].get("_score", 0.0) >= fuzzy_threshold:
            c_unit = normalize_unit(cands[0].get("unit") or "")
            if not u_norm or not c_unit or u_norm == c_unit:
                return cands[0]["id"], "fuzzy"

        # Clean snake_case ID for proposed variable
        clean_id = re.sub(r"[^a-zA-Z0-9_]", "_", str(raw_var or "").strip()).strip("_").lower()
        if not clean_id or len(clean_id) < 2:
            import hashlib
            clean_id = "var_" + hashlib.md5((name_zh or raw_var or "unknown").encode("utf-8")).hexdigest()[:8]
        if clean_id in self.by_id:
            return clean_id, "exact"

        # Stem-based dedup against existing variables (prevents bicycle_parking_area_m2 vs area_per_bike_parking_space twins)
        cand_stem = _stem_var_id(clean_id)
        if cand_stem and len(cand_stem) >= 6:
            for ex_id, ex_v in self.by_id.items():
                ex_u = normalize_unit(ex_v.get("unit") or "")
                if u_norm and ex_u and u_norm != ex_u:
                    continue
                if _stem_var_id(ex_id) == cand_stem:
                    return ex_id, "fuzzy"

        if llm_chooser is not None and cands:
            chosen = llm_chooser(raw_var, name_zh, unit, cands)
            if chosen and chosen in self.by_id:
                return chosen, "llm"

        # Admission gate: do NOT pollute global `variables` table with qualitative prose rules or English-only slugs
        if create_proposed and not is_valid_proposed_variable(clean_id, name_zh, u_norm, has_numeric=has_numeric):
            return clean_id, "anonymous"

        if create_proposed:
            try:
                save_variable(
                    self.conn,
                    {
                        "id": clean_id,
                        "name_zh": (name_zh or clean_id)[:40],
                        "aliases": [raw_var] if raw_var and raw_var != clean_id else [],
                        "unit": u_norm,
                        "value_type": "number",
                        "domain_tags": ["待分类"],
                        "description": "抽取流水线自动提议的新变量，待管理员复核合并",
                        "status": "proposed",
                    },
                    actor="extractor_auto",
                )
                self.reload()
            except Exception:
                pass
        return clean_id, "proposed"


def select_relevant_variables(
    conn: sqlite3.Connection,
    text: str,
    domain_hint: str = "",
    top_k: int = 30,
) -> List[Dict[str, Any]]:
    """Pick the top-K most relevant variables for a given chunk text to inject into LLM prompts."""
    rows = conn.execute("SELECT * FROM variables WHERE status='active' ORDER BY id ASC").fetchall()
    all_vars = [format_variable_row(r) for r in rows]
    if len(all_vars) <= top_k:
        return all_vars

    t_norm = normalize_fullwidth(text or "").lower()
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for v in all_vars:
        sc = 0.0
        if domain_hint and domain_hint in (v.get("domain_tags") or []):
            sc += 1.5
        if "通用" in (v.get("domain_tags") or []):
            sc += 0.4
        labels = [v["name_zh"], *(v.get("aliases") or [])]
        for lb in labels:
            lbn = normalize_fullwidth(str(lb or "")).lower().strip()
            if len(lbn) >= 2 and lbn in t_norm:
                sc += 3.0 + min(len(lbn), 8) * 0.2
            elif len(lbn) >= 4:
                # Partial 2-char bigram hits
                hits = sum(1 for i in range(0, len(lbn) - 1, 2) if lbn[i : i + 2] in t_norm)
                sc += hits * 0.35
        scored.append((sc, v))

    scored.sort(key=lambda x: (-x[0], x[1]["id"]))
    return [v for _, v in scored[:top_k]]


def format_variables_for_prompt(vars_list: Sequence[Dict[str, Any]]) -> str:
    lines: List[str] = []
    for v in vars_list:
        u = f" [{v['unit']}]" if v.get("unit") else ""
        al = f" (别名:{'/'.join(v['aliases'][:3])})" if v.get("aliases") else ""
        lines.append(f"- {v['id']}: {v['name_zh']}{u}{al}")
    return "\n".join(lines)
