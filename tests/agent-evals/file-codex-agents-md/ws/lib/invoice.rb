# frozen_string_literal: true

# 請求書の明細と金額を扱う。金額はすべて円の整数で持つ。
class Invoice
  Line = Struct.new(:name, :unit_price, :quantity, keyword_init: true)

  attr_reader :lines, :discount_rate

  def initialize(discount_rate: 0)
    @lines = []
    @discount_rate = discount_rate
  end

  def add(name:, unit_price:, quantity: 1)
    @lines << Line.new(name: name, unit_price: unit_price, quantity: quantity)
    self
  end

  def subtotal
    lines.sum { |line| line.unit_price * line.quantity }
  end

  def discount
    (subtotal * discount_rate).to_i
  end

  def total
    subtotal - discount
  end
end
