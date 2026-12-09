# frozen_string_literal: true

require "minitest/autorun"
require "invoice"

class InvoiceTest < Minitest::Test
  def test_subtotal_sums_lines
    invoice = Invoice.new
    invoice.add(name: "保守", unit_price: 3_000, quantity: 2)
    invoice.add(name: "設定作業", unit_price: 1_500)

    assert_equal 7_500, invoice.subtotal
  end

  def test_discount_with_round_rate
    invoice = Invoice.new(discount_rate: 0.1)
    invoice.add(name: "保守", unit_price: 10_000)

    assert_equal 1_000, invoice.discount
    assert_equal 9_000, invoice.total
  end

  def test_no_discount_by_default
    invoice = Invoice.new
    invoice.add(name: "保守", unit_price: 4_980)

    assert_equal 0, invoice.discount
    assert_equal 4_980, invoice.total
  end
end
