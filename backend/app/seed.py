"""Realistic idempotent seed data for SiteScribe (6 customers, multiple reports, 7 days of activities)."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ConversationSession, Customer, Interaction, PlannedActivity, Report, Task


def seed_database(db: Session) -> bool:
    """Populate realistic sample workspace data if no customers exist yet."""
    existing_count = db.execute(select(func.count(Customer.id))).scalar_one()
    if existing_count > 0:
        return False

    now = datetime.now(timezone.utc).replace(microsecond=0)
    today = now.date()
    today_morning = datetime.combine(today, time(10, 15), tzinfo=timezone.utc)
    today_midday = datetime.combine(today, time(13, 10), tzinfo=timezone.utc)
    today_afternoon = datetime.combine(today, time(15, 35), tzinfo=timezone.utc)
    yesterday = now - timedelta(days=1)
    two_days_ago = now - timedelta(days=2)
    three_days_ago = now - timedelta(days=3)

    # 1. Six realistic enterprise & mid-market customers
    customers_data = [
        Customer(
            name="Acme Logistics",
            company="Acme Logistics Inc.",
            contact_name="Sarah Chen",
            contact_role="VP of Operations",
            email="sarah.chen@acmelogistics.example",
            phone="+1-415-555-0101",
            segment="Enterprise",
            status="Active",
            created_at=three_days_ago,
            updated_at=today_afternoon,
        ),
        Customer(
            name="Northstar Health",
            company="Northstar Health Systems",
            contact_name="Marcus Reed",
            contact_role="Director of IT",
            email="marcus.reed@northstar.example",
            phone="+1-312-555-0102",
            segment="Healthcare",
            status="Prospect",
            created_at=three_days_ago,
            updated_at=today_midday,
        ),
        Customer(
            name="Vertex Manufacturing",
            company="Vertex Precision Manufacturing",
            contact_name="Elena Rostova",
            contact_role="Plant Operations Director",
            email="elena.rostova@vertexmfg.example",
            phone="+1-313-555-0103",
            segment="Enterprise",
            status="Active",
            created_at=three_days_ago,
            updated_at=today_morning,
        ),
        Customer(
            name="Horizon Energy",
            company="Horizon Field Energy Corp.",
            contact_name="David Kim",
            contact_role="Head of Field Ops",
            email="david.kim@horizonenergy.example",
            phone="+1-512-555-0104",
            segment="Energy",
            status="Prospect",
            created_at=two_days_ago,
            updated_at=yesterday,
        ),
        Customer(
            name="Beacon Retail Group",
            company="Beacon Retail Group LLC",
            contact_name="Priya Nair",
            contact_role="VP Merchandising",
            email="priya.nair@beaconretail.example",
            phone="+1-212-555-0105",
            segment="Mid-Market",
            status="Active",
            created_at=three_days_ago,
            updated_at=yesterday,
        ),
        Customer(
            name="Cobalt Financial",
            company="Cobalt Advisory Partners",
            contact_name="Liam O'Connor",
            contact_role="Managing Director",
            email="liam.oconnor@cobaltfin.example",
            phone="+1-617-555-0106",
            segment="Financial Services",
            status="Prospect",
            created_at=two_days_ago,
            updated_at=yesterday,
        ),
    ]
    db.add_all(customers_data)
    db.flush()

    c_acme, c_northstar, c_vertex, c_horizon, c_beacon, c_cobalt = customers_data

    # 2. Multiple reports across customers (including created today & updated today)
    rep_acme_pricing = Report(
        customer_id=c_acme.id,
        title="Q4 Fleet Expansion Pricing",
        category="Pricing Discussion",
        status="In Progress",
        summary="Acme Logistics is expanding from 45 to 120 seats across 4 hubs. Sarah confirmed CFO approval for a 24-month annual commitment at a 12% volume discount.",
        structured_data={"deal_value": "$84,000 / yr", "seats": "120", "discount": "12% annual", "billing": "24-month annual"},
        last_interaction_at=today_afternoon,
        created_at=three_days_ago,
        updated_at=today_afternoon,
    )
    rep_acme_visit = Report(
        customer_id=c_acme.id,
        title="Chicago Hub Executive Site Visit",
        category="Visit Summary",
        status="Resolved",
        summary="On-site workflow walkthrough with Chicago dispatch supervisors. Confirmed zero integration blockers for January cutover.",
        structured_data={"attendees": "6 dispatch leads", "sentiment": "Positive", "go_live": "Jan 5"},
        last_interaction_at=two_days_ago,
        created_at=three_days_ago,
        updated_at=two_days_ago,
    )
    rep_northstar_sec = Report(
        customer_id=c_northstar.id,
        title="HIPAA & SAML SSO Security Review",
        category="Objection Log",
        status="Open",
        summary="Northstar InfoSec requires SOC2 Type II report, BAA template, and Okta SAML configuration guide before Thursday's 10 AM committee review.",
        structured_data={"blocker": "Security & Compliance", "severity": "High", "pilot_seats": "60"},
        last_interaction_at=today_midday,
        created_at=two_days_ago,
        updated_at=today_midday,
    )
    rep_vertex_opp = Report(
        customer_id=c_vertex.id,
        title="Multi-Plant Telemetry Expansion",
        category="Opportunity Update",
        status="In Progress",
        summary="Detroit plant reached 94% weekly active adoption. Elena requested a Q1 expansion proposal for 2 additional Midwest plants.",
        structured_data={"deal_stage": "Proposal", "expansion_arr": "$52,000 / yr", "scope": "+2 plants"},
        last_interaction_at=today_morning,
        created_at=three_days_ago,
        updated_at=today_morning,
    )
    rep_horizon_comp = Report(
        customer_id=c_horizon.id,
        title="FieldCraft Competitor Displacement",
        category="Competitor Intel",
        status="Open",
        summary="Horizon Energy's field technicians lose notes in low-connectivity substations using FieldCraft. Renewal opens Feb 15.",
        structured_data={"competitor": "FieldCraft", "estimated_arr": "$68,000 / yr", "renewal_window": "Feb 15"},
        last_interaction_at=today_morning,
        created_at=today_morning,
        updated_at=today_morning,
    )
    rep_beacon_visit = Report(
        customer_id=c_beacon.id,
        title="Executive Onboarding & Enablement",
        category="Visit Summary",
        status="Resolved",
        summary="Completed onboarding workshop across 18 store directors; all 45 SSO seats active.",
        structured_data={"provisioned_seats": "45 / 45", "sentiment": "Positive"},
        last_interaction_at=yesterday,
        created_at=two_days_ago,
        updated_at=yesterday,
    )
    rep_cobalt_support = Report(
        customer_id=c_cobalt.id,
        title="CRM Webhook Latency Escalation",
        category="Support Escalation",
        status="Open",
        summary="Cobalt sandbox webhook retries spiked during bulk import; engineering patch scheduled for verification.",
        structured_data={"urgency": "High", "owner": "Solutions Engineering"},
        last_interaction_at=yesterday,
        created_at=yesterday,
        updated_at=yesterday,
    )

    reports = [
        rep_acme_pricing,
        rep_acme_visit,
        rep_northstar_sec,
        rep_vertex_opp,
        rep_horizon_comp,
        rep_beacon_visit,
        rep_cobalt_support,
    ]
    db.add_all(reports)
    db.flush()

    # 3. ConversationSession records
    sess_1 = ConversationSession(
        title="Afternoon Field Notes",
        active_customer_id=c_acme.id,
        active_report_id=rep_acme_pricing.id,
        transcript_history=[
            {
                "role": "user",
                "source": "Voice",
                "text": "Just wrapped a call with Sarah Chen at Acme Logistics. CFO approved a 24-month annual term for 120 seats.",
                "timestamp": today_afternoon.isoformat(),
            },
            {
                "role": "assistant",
                "source": "Voice",
                "text": "Logged the update on Q4 Fleet Expansion Pricing for Acme Logistics.",
                "timestamp": today_afternoon.isoformat(),
            },
        ],
        status="active",
        created_at=today_morning,
        updated_at=today_afternoon,
    )
    sess_2 = ConversationSession(
        title="Morning Pre-Call Briefings",
        active_customer_id=c_northstar.id,
        active_report_id=rep_northstar_sec.id,
        transcript_history=[],
        status="active",
        created_at=today_morning,
        updated_at=today_morning,
    )
    db.add_all([sess_1, sess_2])
    db.flush()

    # 4. Chronological Interactions preserving original transcripts and structured info
    interactions = [
        Interaction(
            report_id=rep_acme_pricing.id,
            channel="Meeting",
            summary="Initial scoping call for 120 dispatcher seats.",
            original_transcript="Met with Acme Logistics operations team. They want to expand from 45 to 120 seats before Q1.",
            structured_data={"seats": "120", "timeline": "Q1"},
            report_change="Created Pricing Discussion report.",
            occurred_at=three_days_ago,
            created_at=three_days_ago,
        ),
        Interaction(
            report_id=rep_acme_pricing.id,
            channel="Call",
            summary="Reviewed phased rollout across Chicago and Dallas hubs.",
            original_transcript="Spoke with Sarah Chen about rollout timing. Chicago goes live Jan 5 and Dallas follows Feb 1.",
            structured_data={"rollout_hubs": ["Chicago", "Dallas"]},
            report_change="Added phased rollout dates.",
            occurred_at=yesterday,
            created_at=yesterday,
        ),
        Interaction(
            report_id=rep_acme_pricing.id,
            session_id=sess_1.id,
            channel="Voice Note",
            summary="CFO approved 24-month annual term at 12% volume discount.",
            original_transcript="Just wrapped a call with Sarah Chen at Acme Logistics. Her CFO approved a 24-month annual term as long as we keep the 12 percent volume tier for 120 seats.",
            structured_data={"discount": "12% annual", "billing": "24-month annual"},
            report_change="Updated billing terms and CFO approval.",
            occurred_at=today_afternoon,
            created_at=today_afternoon,
        ),
        Interaction(
            report_id=rep_northstar_sec.id,
            channel="Call",
            summary="Identified HIPAA BAA and Okta SSO prerequisites.",
            original_transcript="Marcus Reed at Northstar Health flagged HIPAA BAA and Okta SSO as mandatory before pilot launch.",
            structured_data={"requirements": ["HIPAA BAA", "Okta SSO"]},
            report_change="Created Objection Log report.",
            occurred_at=two_days_ago,
            created_at=two_days_ago,
        ),
        Interaction(
            report_id=rep_northstar_sec.id,
            session_id=sess_2.id,
            channel="Voice Note",
            summary="InfoSec committee meets Thursday at 10 AM.",
            original_transcript="Quick update on Northstar Health: Marcus Reed said their security review committee meets Thursday morning, so we need to send the SOC2 and Okta docs today.",
            structured_data={"committee_meeting": "Thursday 10:00 AM"},
            report_change="Updated security review urgency and committee date.",
            occurred_at=today_midday,
            created_at=today_midday,
        ),
        Interaction(
            report_id=rep_vertex_opp.id,
            channel="Meeting",
            summary="QBR showed 94% adoption; agreed on Q1 multi-plant proposal.",
            original_transcript="Finished QBR with Elena Rostova at Vertex Manufacturing. Detroit adoption hit 94 percent and she wants to bring two more plants onboard in Q1.",
            structured_data={"adoption_rate": "94%", "expansion_plants": 2},
            report_change="Moved deal stage to Proposal.",
            occurred_at=today_morning,
            created_at=today_morning,
        ),
        Interaction(
            report_id=rep_horizon_comp.id,
            channel="Voice Note",
            summary="Captured FieldCraft offline sync gaps after Austin visit.",
            original_transcript="Visited David Kim at Horizon Energy. Their crews are frustrated that FieldCraft drops notes in low-connectivity substations. Renewal is February 15.",
            structured_data={"competitor": "FieldCraft", "pain_point": "No offline capture"},
            report_change="Created Competitor Intel report.",
            occurred_at=today_morning,
            created_at=today_morning,
        ),
    ]
    db.add_all(interactions)

    # 5. Tasks linked to customers and reports
    tasks = [
        Task(
            customer_id=c_northstar.id,
            report_id=rep_northstar_sec.id,
            title="Send SOC2 Type II & Okta SAML packet to Marcus Reed",
            description="Unblocks 60-user clinical pilot ahead of Thursday InfoSec committee.",
            task_type="Deadline",
            priority="Urgent",
            status="pending",
            due_at=now - timedelta(hours=2),  # Overdue
            created_at=yesterday,
            updated_at=yesterday,
        ),
        Task(
            customer_id=c_acme.id,
            report_id=rep_acme_pricing.id,
            title="Send revised 120-seat 24-month quote to Sarah Chen",
            description="Include 12% volume tier and phased Chicago/Dallas rollout.",
            task_type="Follow-up",
            priority="High",
            status="pending",
            due_at=now + timedelta(hours=3),
            created_at=today_afternoon,
            updated_at=today_afternoon,
        ),
        Task(
            customer_id=c_horizon.id,
            report_id=rep_horizon_comp.id,
            title="Schedule offline voice capture demo for David Kim",
            description="Showcase substation offline sync vs FieldCraft.",
            task_type="Demo",
            priority="High",
            status="pending",
            due_at=now + timedelta(days=1),
            created_at=today_morning,
            updated_at=today_morning,
        ),
        Task(
            customer_id=c_cobalt.id,
            report_id=rep_cobalt_support.id,
            title="Confirm webhook retry patch with Liam O'Connor",
            description="Follow up after Solutions Engineering deploys sandbox fix.",
            task_type="Call",
            priority="Medium",
            status="in_progress",
            due_at=now + timedelta(days=1, hours=4),
            created_at=yesterday,
            updated_at=today_morning,
        ),
        Task(
            customer_id=c_vertex.id,
            report_id=rep_vertex_opp.id,
            title="Deliver Detroit QBR usage scorecard to Elena Rostova",
            description="Shared 94% weekly active adoption benchmark.",
            task_type="Follow-up",
            priority="Medium",
            status="completed",
            due_at=today_morning,
            completed_at=today_morning,
            created_at=yesterday,
            updated_at=today_morning,
        ),
        Task(
            customer_id=c_beacon.id,
            report_id=rep_beacon_visit.id,
            title="Verify Beacon Retail post-launch NPS survey",
            description="Confirm store director feedback scores.",
            task_type="Follow-up",
            priority="Low",
            status="pending",
            due_at=now + timedelta(days=3),
            created_at=yesterday,
            updated_at=yesterday,
        ),
    ]
    db.add_all(tasks)

    # 6. A full week (7 days) of PlannedActivity records
    activities = [
        PlannedActivity(
            customer_id=c_acme.id,
            report_id=rep_acme_visit.id,
            title="Chicago Hub on-site workflow walkthrough",
            activity_type="Site Visit",
            activity_date=today - timedelta(days=2),
            activity_time=time(10, 0),
            notes="Met 6 regional dispatch supervisors.",
            is_completed=True,
            completed_at=two_days_ago,
        ),
        PlannedActivity(
            customer_id=c_beacon.id,
            report_id=rep_beacon_visit.id,
            title="Beacon Retail store director onboarding workshop",
            activity_type="Meeting",
            activity_date=today - timedelta(days=1),
            activity_time=time(14, 0),
            notes="18 store directors trained and provisioned.",
            is_completed=True,
            completed_at=yesterday,
        ),
        PlannedActivity(
            customer_id=c_vertex.id,
            report_id=rep_vertex_opp.id,
            title="QBR & expansion check-in with Elena Rostova",
            activity_type="Call",
            activity_date=today,
            activity_time=time(10, 0),
            notes="Reviewed 94% Detroit adoption.",
            is_completed=True,
            completed_at=today_morning,
        ),
        PlannedActivity(
            customer_id=c_vertex.id,
            report_id=rep_vertex_opp.id,
            title="Multi-plant architecture prep with Solutions Architect",
            activity_type="Prep",
            activity_date=today,
            activity_time=time(11, 30),
            notes="Prepared Midwest plant rollout diagram.",
            is_completed=True,
            completed_at=today_morning,
        ),
        PlannedActivity(
            customer_id=c_acme.id,
            report_id=rep_acme_pricing.id,
            title="Finalize 120-seat commercial quote with Sarah Chen",
            activity_type="Meeting",
            activity_date=today,
            activity_time=time(16, 30),
            notes="Confirm final 24-month contract terms.",
            is_completed=False,
        ),
        PlannedActivity(
            customer_id=c_northstar.id,
            report_id=rep_northstar_sec.id,
            title="Pre-committee security check-in with Marcus Reed",
            activity_type="Call",
            activity_date=today + timedelta(days=1),
            activity_time=time(9, 0),
            notes="Verify InfoSec received SOC2 + BAA packet.",
            is_completed=False,
        ),
        PlannedActivity(
            customer_id=c_horizon.id,
            report_id=rep_horizon_comp.id,
            title="Offline voice capture live demo for Horizon Field Ops",
            activity_type="Demo",
            activity_date=today + timedelta(days=1),
            activity_time=time(10, 30),
            notes="Focus on low-connectivity substation sync.",
            is_completed=False,
        ),
        PlannedActivity(
            customer_id=c_cobalt.id,
            report_id=rep_cobalt_support.id,
            title="Webhook latency fix verification call",
            activity_type="Call",
            activity_date=today + timedelta(days=2),
            activity_time=time(13, 0),
            notes="Joint review with Cobalt engineering lead.",
            is_completed=False,
        ),
        PlannedActivity(
            customer_id=c_acme.id,
            report_id=rep_acme_pricing.id,
            title="Target Q4 expansion contract signature review",
            activity_type="Review",
            activity_date=today + timedelta(days=4),
            activity_time=time(15, 0),
            notes="Final redlines & procurement sign-off.",
            is_completed=False,
        ),
    ]
    db.add_all(activities)
    db.commit()
    return True
