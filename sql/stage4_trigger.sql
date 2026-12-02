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
