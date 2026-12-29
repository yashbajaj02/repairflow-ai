SCHEDULE_QUERY = """
SELECT t.name AS technician, s.starts_at, s.ends_at, v.id AS visit_id,
       c.name AS customer, v.status
FROM schedule a JOIN slots s ON s.id = a.slot_id
JOIN technicians t ON t.id = a.technician_id
JOIN visits v ON v.id = a.visit_id JOIN customers c ON c.id = v.customer_id
ORDER BY t.name, s.starts_at
"""
HUMAN_HANDOFF_QUERY = {"next_step": "human_review"}

DASHBOARD_QUERY = """
SELECT jsonb_build_object(
  'status_counts', COALESCE((
    SELECT jsonb_agg(to_jsonb(x) ORDER BY x.status)
    FROM (
      SELECT CASE WHEN o.status='pending' OR v.status='reschedule_needed' THEN 'held'
                  ELSE v.status END AS status, count(*) AS count
      FROM schedule a JOIN visits v ON v.id=a.visit_id
      LEFT JOIN slot_offers o ON o.visit_id=v.id
      GROUP BY 1
    ) x
  ), '[]'::jsonb),
  'visits', (SELECT count(*) FROM schedule),
  'cancelled_visits', (SELECT count(*) FROM visits WHERE status='cancelled'),
  'technicians', COALESCE((
    SELECT jsonb_agg(to_jsonb(t) ORDER BY t.id) FROM technicians t
  ), '[]'::jsonb),
  'waiting', COALESCE((
    SELECT jsonb_agg(to_jsonb(x) ORDER BY x.priority)
    FROM (
      SELECT w.*,c.name,o.status AS offer_status
      FROM waiting_list w JOIN customers c ON c.id=w.customer_id
      LEFT JOIN slot_offers o ON o.waiting_id=w.id
    ) x
  ), '[]'::jsonb),
  'reviews', (SELECT count(*) FROM review_items WHERE resolved_by IS NULL),
  'customers', COALESCE((
    SELECT jsonb_agg(to_jsonb(x) ORDER BY x.visit_id)
    FROM (
      SELECT v.id AS visit_id,c.name,c.opted_out,v.status
      FROM schedule a JOIN visits v ON v.id=a.visit_id JOIN customers c ON c.id=v.customer_id
    ) x
  ), '[]'::jsonb),
  'schedule', COALESCE((
    SELECT jsonb_agg(to_jsonb(x) ORDER BY x.technician,x.starts_at)
    FROM (
      SELECT t.name AS technician,s.starts_at,s.ends_at,v.id AS visit_id,
             c.name AS customer,v.status
      FROM schedule a JOIN slots s ON s.id=a.slot_id
      JOIN technicians t ON t.id=a.technician_id
      JOIN visits v ON v.id=a.visit_id JOIN customers c ON c.id=v.customer_id
    ) x
  ), '[]'::jsonb),
  'reviews_list', COALESCE((
    SELECT jsonb_agg(to_jsonb(x) ORDER BY x.created_at DESC)
    FROM (
      SELECT r.*,c.transcript,c.created_at
      FROM review_items r JOIN call_responses c ON c.event_id=r.event_id
      WHERE r.resolved_by IS NULL
    ) x
  ), '[]'::jsonb)
)
"""
MONGO_SHELL_QUERY = 'db.decision_logs.find({"next_step":"human_review"}).sort({"created_at":-1})'
