# frozen_string_literal: true

# API キーごとに 1 分あたりの回数を数える。
class RateLimiter
  LIMITS = { "free" => 60, "pro" => 600 }.freeze

  def initialize(clock: -> { Time.now.to_i })
    @clock = clock
    @counts = Hash.new(0)
  end

  # 許可なら [true, nil]、拒否なら [false, retry_after 秒] を返す。
  def check(api_key, plan)
    window = @clock.call / 60
    key = "#{api_key}:#{window}"
    @counts[key] += 1
    if @counts[key] > LIMITS.fetch(plan)
      [false, 60]
    else
      [true, nil]
    end
  end
end
