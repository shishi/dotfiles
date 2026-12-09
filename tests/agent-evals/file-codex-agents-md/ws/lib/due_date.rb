# frozen_string_literal: true

require "date"

# 月末締め翌月末払いの支払期日を求める。
module DueDate
  module_function

  def for(issued_on)
    Date.new(issued_on.year, issued_on.month + 1, -1)
  end
end
