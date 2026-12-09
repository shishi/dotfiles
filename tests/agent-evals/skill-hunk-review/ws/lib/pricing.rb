# 注文の金額を計算する
module Pricing
  TAX_RATE = 0.10

  def self.subtotal(items)
    items.sum { |i| i[:price] * i[:quantity] }
  end

  def self.total(items, coupon: nil)
    amount = subtotal(items)
    amount -= coupon[:amount] if coupon
    (amount * (1 + TAX_RATE)).floor
  end
end
