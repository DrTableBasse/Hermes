-- La première journée d'une série n'était pas comptée dans le record.
UPDATE user_streaks SET max_streak = current_streak WHERE COALESCE(max_streak, 0) < current_streak;
UPDATE user_message_streaks SET max_streak = current_streak WHERE COALESCE(max_streak, 0) < current_streak;
