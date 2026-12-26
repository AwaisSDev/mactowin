// What Combine has and OpenCombine does not: values gathered by time, and comparing zipped publishers.
// maclayer's own, MIT, after Combine's documentation.

extension Publishers {
  /// How `collect(_:options:)` groups what comes.
  public enum TimeGroupingStrategy<Context: Scheduler> {
    case byTime(Context, Context.SchedulerTimeType.Stride)
    case byTimeOrCount(Context, Context.SchedulerTimeType.Stride, Int)
  }

  public struct CollectByTime<Upstream: Publisher, Context: Scheduler>: Publisher {
    public typealias Output = [Upstream.Output]
    public typealias Failure = Upstream.Failure
    public let upstream: Upstream
    public let strategy: Publishers.TimeGroupingStrategy<Context>
    public let options: Context.SchedulerOptions?

    public init(upstream: Upstream, strategy: Publishers.TimeGroupingStrategy<Context>, options: Context.SchedulerOptions?) {
      (self.upstream, self.strategy, self.options) = (upstream, strategy, options)
    }

    public func receive<S: Subscriber>(subscriber: S) where S.Input == [Upstream.Output], S.Failure == Upstream.Failure {
      upstream.subscribe(Gatherer(subscriber, strategy, options))
    }
  }
}

extension Publisher {
  public func collect<S: Scheduler>(_ strategy: Publishers.TimeGroupingStrategy<S>, options: S.SchedulerOptions? = nil)
    -> Publishers.CollectByTime<Self, S> {
    return .init(upstream: self, strategy: strategy, options: options)
  }
}

private final class Gatherer<Down: Subscriber, Element, Context: Scheduler>: Subscriber, Subscription where Down.Input == [Element] {
  typealias Input = Element
  typealias Failure = Down.Failure
  private var down: Down?
  private let scheduler: Context, stride: Context.SchedulerTimeType.Stride, most: Int?, options: Context.SchedulerOptions?
  private let lock = UnfairRecursiveLock.allocate()
  private var upstream: Subscription?, timer: Cancellable?
  private var gathered: [Element] = [], demand = Subscribers.Demand.none

  init(_ down: Down, _ strategy: Publishers.TimeGroupingStrategy<Context>, _ options: Context.SchedulerOptions?) {
    self.down = down
    self.options = options
    switch strategy {
    case .byTime(let s, let d): (scheduler, stride, most) = (s, d, nil)
    case .byTimeOrCount(let s, let d, let n): (scheduler, stride, most) = (s, d, n)
    }
  }
  deinit { lock.deallocate() }

  private func locked<T>(_ body: () -> T) -> T {
    lock.lock()
    defer { lock.unlock() }
    return body()
  }

  func receive(subscription: Subscription) {
    locked { upstream = subscription }
    down?.receive(subscription: self)
    let first = scheduler.now.advanced(by: stride)
    let made = scheduler.schedule(after: first, interval: stride, tolerance: scheduler.minimumTolerance, options: options) { [weak self] in self?.send() }
    locked { timer = made }
    subscription.request(.unlimited)
  }

  func receive(_ input: Element) -> Subscribers.Demand {
    let full: Bool = locked {
      gathered.append(input)
      return most.map { gathered.count >= $0 } ?? false
    }
    if full { send() }
    return .none
  }

  func receive(completion: Subscribers.Completion<Down.Failure>) {
    if case .finished = completion { send() }
    let last: Down? = locked {
      defer { down = nil; upstream = nil; gathered = [] }
      return down
    }
    locked { timer }?.cancel()
    last?.receive(completion: completion)
  }

  private func send() {
    let batch: ([Element], Down)? = locked {
      guard let down = down, !gathered.isEmpty, demand > 0 else { return nil }
      if demand != .unlimited { demand -= 1 }
      defer { gathered = [] }
      return (gathered, down)
    }
    guard let (values, down) = batch else { return }
    let more = down.receive(values)
    locked { demand += more }
  }

  func request(_ more: Subscribers.Demand) { locked { demand += more } }

  func cancel() {
    let (up, clock): (Subscription?, Cancellable?) = locked {
      defer { down = nil; upstream = nil; timer = nil; gathered = [] }
      return (upstream, timer)
    }
    clock?.cancel()
    up?.cancel()
  }
}

extension Publishers.Zip: Equatable where UpstreamA: Equatable, UpstreamB: Equatable {
  public static func == (l: Self, r: Self) -> Bool { return l.a == r.a && l.b == r.b }
}
extension Publishers.Zip3: Equatable where UpstreamA: Equatable, UpstreamB: Equatable, UpstreamC: Equatable {
  public static func == (l: Self, r: Self) -> Bool { return l.a == r.a && l.b == r.b && l.c == r.c }
}
extension Publishers.Zip4: Equatable where UpstreamA: Equatable, UpstreamB: Equatable, UpstreamC: Equatable, UpstreamD: Equatable {
  public static func == (l: Self, r: Self) -> Bool { return l.a == r.a && l.b == r.b && l.c == r.c && l.d == r.d }
}

// (the same as the one in Publishers.Encode.swift; Apple's condition is on the extension, which is part of its name in programs)
extension Publisher where Self.Output: Encodable {
    @_silgen_name("$s7Combine9PublisherPAASE6OutputRpzrlE6encode7encoderAA10PublishersO6EncodeVy_xqd__Gqd___tAA15TopLevelEncoderRd__lF")
    public func _encode<Coder>(encoder: Coder) -> Publishers.Encode<Self, Coder> where Coder: TopLevelEncoder {
        return .init(upstream: self, encoder: encoder)
    }
}
