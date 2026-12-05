-- ===== TRANSACTION: quiz generator (run_generator / fill_quiz in app/app.py) =====

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

INSERT INTO Quiz (ownerId, title, description, quizType, visibility, category, eraStartYear, eraEndYear)
VALUES (1, 'Example Quiz', 'Generated from F1 data, 2005 to 2020', 'SYSTEM', 'PUBLIC', 'All topics', 2005, 2020);

-- Circuit King: JOIN (4 tables) + GROUP BY + HAVING with subquery
SELECT d.driverId, CONCAT(d.forename, ' ', d.surname) AS name, COUNT(*) AS wins
FROM RaceResult rr
JOIN Race r ON r.raceId = rr.raceId
JOIN Circuit c ON c.circuitId = r.circuitId
JOIN Driver d ON d.driverId = rr.driverId
WHERE rr.finishPosition = 1 AND c.circuitId = 9 AND r.year BETWEEN 2005 AND 2020
GROUP BY d.driverId, d.forename, d.surname
HAVING COUNT(*) =
(SELECT COUNT(*) FROM RaceResult rr2
JOIN Race r2 ON r2.raceId = rr2.raceId
WHERE rr2.finishPosition = 1 AND r2.circuitId = 9 AND r2.year BETWEEN 2005 AND 2020
GROUP BY rr2.driverId
ORDER BY COUNT(*) DESC
LIMIT 1);

-- Pole without win: JOIN + GROUP BY + NOT EXISTS subquery
SELECT d.driverId, CONCAT(d.forename, ' ', d.surname) AS name, COUNT(*) AS poles
FROM Qualifying q
JOIN Race r ON r.raceId = q.raceId
JOIN Driver d ON d.driverId = q.driverId
WHERE r.year = 2012 AND q.position = 1
AND NOT EXISTS (SELECT 1 FROM RaceResult rr
                JOIN Race r2 ON r2.raceId = rr.raceId
                WHERE rr.driverId = q.driverId AND r2.year = r.year AND rr.finishPosition = 1)
GROUP BY d.driverId, d.forename, d.surname
ORDER BY poles DESC
LIMIT 2;

-- Most podiums: JOIN + GROUP BY
SELECT d.driverId, CONCAT(d.forename, ' ', d.surname) AS name, COUNT(*) AS podiums
FROM RaceResult rr
JOIN Race r ON r.raceId = rr.raceId
JOIN Driver d ON d.driverId = rr.driverId
WHERE rr.finishPosition <= 3 AND r.year BETWEEN 2005 AND 2020
GROUP BY d.driverId, d.forename, d.surname
ORDER BY podiums DESC
LIMIT 4;

COMMIT;

-- on error, or if fewer than 3 questions were built:
ROLLBACK;


-- ===== TRIGGER: trg_score_answer (sql/stage4_trigger.sql) =====

DELIMITER //

CREATE TRIGGER trg_score_answer
  AFTER INSERT ON AttemptAnswer
  FOR EACH ROW
BEGIN
  SET @correct = (SELECT isCorrect FROM AnswerOption
                  WHERE questionId = new.questionId AND label = new.selectedLabel);
  IF @correct = 1 THEN
    UPDATE QuizAttempt SET score = score + 1 WHERE attemptId = new.attemptId;
  END IF;

  SET @total = (SELECT totalQuestions FROM QuizAttempt WHERE attemptId = new.attemptId);
  IF @total = 0 THEN
    SET @count = (SELECT COUNT(*) FROM QuizQuestion qq
                  JOIN QuizAttempt qa ON qa.quizId = qq.quizId
                  WHERE qa.attemptId = new.attemptId);
    UPDATE QuizAttempt SET totalQuestions = @count WHERE attemptId = new.attemptId;
  END IF;
END //

DELIMITER ;


-- ===== STORED PROCEDURE: FinishAttempt (sql/stage4_procedure.sql) =====

DELIMITER //

CREATE PROCEDURE FinishAttempt (IN p_attemptId INT)
BEGIN
  DECLARE v_score INT DEFAULT 0;
  DECLARE v_total INT DEFAULT 0;
  DECLARE v_percent INT DEFAULT 0;
  DECLARE v_userId INT DEFAULT 0;
  DECLARE v_better INT DEFAULT 0;
  DECLARE v_rank INT DEFAULT 1;
  DECLARE v_badge VARCHAR(30) DEFAULT '';
  DECLARE v_weakest VARCHAR(100) DEFAULT 'None';
  DECLARE v_count INT DEFAULT 0;
  DECLARE v_sumTime BIGINT DEFAULT 0;
  DECLARE v_avgSec DECIMAL(10,1) DEFAULT 0;
  DECLARE v_time INT DEFAULT 0;
  DECLARE done INT DEFAULT 0;
  DECLARE timecur CURSOR FOR
    SELECT timeTakenMs FROM AttemptAnswer WHERE attemptId = p_attemptId AND timeTakenMs IS NOT NULL;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET done = 1;

  UPDATE QuizAttempt SET completedAt = NOW() WHERE attemptId = p_attemptId;

  SELECT score, totalQuestions, userId INTO v_score, v_total, v_userId
  FROM QuizAttempt WHERE attemptId = p_attemptId;

  IF v_total = 0 THEN
    SET v_percent = 0;
  ELSE
    SET v_percent = ROUND(v_score * 100 / v_total);
  END IF;

  SELECT COUNT(*) INTO v_better
  FROM (SELECT qa.userId, SUM(qa.score) AS totalScore
        FROM QuizAttempt qa
        JOIN User u ON u.userId = qa.userId
        WHERE qa.completedAt IS NOT NULL
        GROUP BY qa.userId) t
  WHERE t.totalScore > (SELECT SUM(score) FROM QuizAttempt
                        WHERE userId = v_userId AND completedAt IS NOT NULL);
  SET v_rank = v_better + 1;

  SELECT q.category INTO v_weakest
  FROM AttemptAnswer aa
  JOIN QuizAttempt qa ON qa.attemptId = aa.attemptId
  JOIN AnswerOption ao ON ao.questionId = aa.questionId AND ao.label = aa.selectedLabel
  JOIN Question q ON q.questionId = aa.questionId
  WHERE qa.userId = v_userId
  GROUP BY q.category
  ORDER BY SUM(ao.isCorrect) / COUNT(*) ASC, COUNT(*) DESC
  LIMIT 1;

  SET done = 0;
  OPEN timecur;
  REPEAT
    FETCH timecur INTO v_time;
    IF done = 0 THEN
      SET v_sumTime = v_sumTime + v_time;
      SET v_count = v_count + 1;
    END IF;
  UNTIL done
  END REPEAT;
  CLOSE timecur;

  IF v_count > 0 THEN
    SET v_avgSec = ROUND(v_sumTime / v_count / 1000, 1);
  END IF;

  IF v_percent >= 90 THEN
    SET v_badge = 'Pole Position';
  ELSEIF v_percent >= 70 THEN
    SET v_badge = 'Podium';
  ELSEIF v_percent >= 40 THEN
    SET v_badge = 'Points Finish';
  ELSE
    SET v_badge = 'Back of the Grid';
  END IF;

  SELECT v_score AS score, v_total AS totalQuestions, v_percent AS percent,
         v_rank AS userRank, v_badge AS badge, v_weakest AS weakestCategory,
         v_avgSec AS avgTimeSec;
END //

DELIMITER ;

CALL FinishAttempt(1);


-- ===== CONSTRAINTS: CHECK constraints (sql/stage4_migration.sql) =====

ALTER TABLE Quiz ADD CONSTRAINT chk_quiz_era_order CHECK (eraStartYear <= eraEndYear);
ALTER TABLE Quiz ADD CONSTRAINT chk_quiz_era_start CHECK (eraStartYear >= 1950);
ALTER TABLE Quiz ADD CONSTRAINT chk_quiz_type CHECK (quizType IN ('SYSTEM', 'CUSTOM', 'DAILY'));
ALTER TABLE Quiz ADD CONSTRAINT chk_quiz_visibility CHECK (visibility IN ('PUBLIC', 'PRIVATE'));
ALTER TABLE Question ADD CONSTRAINT chk_question_difficulty CHECK (difficulty IN ('EASY', 'MEDIUM', 'HARD'));
ALTER TABLE AttemptAnswer ADD CONSTRAINT chk_answer_time CHECK (timeTakenMs >= 0);
ALTER TABLE RaceResult ADD CONSTRAINT chk_raceresult_points CHECK (points >= 0);
