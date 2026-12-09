# frozen_string_literal: true

require "minitest/autorun"
require "due_date"

class DueDateTest < Minitest::Test
  def test_end_of_next_month
    assert_equal Date.new(2026, 5, 31), DueDate.for(Date.new(2026, 4, 10))
  end

  def test_february_end
    assert_equal Date.new(2027, 2, 28), DueDate.for(Date.new(2027, 1, 31))
  end

  def test_december_issue_rolls_over_year
    assert_equal Date.new(2027, 1, 31), DueDate.for(Date.new(2026, 12, 15))
  end
end
