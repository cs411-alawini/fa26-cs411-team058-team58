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
