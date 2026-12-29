SCHEDULE_QUERY = """
SELECT t.name AS technician, s.starts_at, s.ends_at, v.id AS visit_id,
       c.name AS customer, v.status
FROM schedule a JOIN slots s ON s.id = a.slot_id
JOIN technicians t ON t.id = a.technician_id
JOIN visits v ON v.id = a.visit_id JOIN customers c ON c.id = v.customer_id
WHERE (s.starts_at AT TIME ZONE 'Asia/Kolkata')::date =
      (now() AT TIME ZONE 'Asia/Kolkata')::date + 1
ORDER BY t.name, s.starts_at
"""
HUMAN_HANDOFF_QUERY = {"next_step": "human_review"}
MONGO_SHELL_QUERY = 'db.decision_logs.find({"next_step":"human_review"}).sort({"created_at":-1})'
