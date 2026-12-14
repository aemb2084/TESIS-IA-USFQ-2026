using System.Collections.Generic;
using System.Linq;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-BUGFIX-TIA-PORTAL-HUERFANO: a connection attempt that times out leaves the TIA Portal
    /// process it started running (measured on 2026-11-17: three Siemens.Automation.Portal.exe,
    /// children of PlcMcp.Tia.exe, after three attempts of 180 s). The server closes the TIA
    /// Portal processes that are its own children and that no adopted connection uses.
    /// </summary>
    public class OwnPortalProcessesTests
    {
        private sealed class Fake
        {
            public List<int> Children { get; } = new List<int>();

            public List<int> Closed { get; } = new List<int>();

            public OwnPortalProcesses Build() =>
                new OwnPortalProcesses(() => Children.ToList(), pid =>
                {
                    Closed.Add(pid);
                    Children.Remove(pid);
                });
        }

        [Fact]
        public void GivenAnAttemptThatTimedOut_WhenItIsAbandoned_ThenThePortalItStartedIsClosed()
        {
            var fake = new Fake();
            var own = fake.Build();
            var before = own.Snapshot();
            fake.Children.Add(40052); // the Portal the hung constructor started

            var closed = own.CloseStartedSince(before);

            Assert.Equal(new[] { 40052 }, closed);
            Assert.Equal(new[] { 40052 }, fake.Closed);
        }

        [Fact]
        public void ThePortalOfAnAdoptedConnectionIsNeverClosedByALaterAbandonedAttempt()
        {
            var fake = new Fake();
            var own = fake.Build();
            fake.Children.Add(100); // an earlier attempt that connected and is in use
            own.MarkAdopted(100);
            var before = own.Snapshot();
            fake.Children.Add(200);

            own.CloseStartedSince(before);

            Assert.Equal(new[] { 200 }, fake.Closed);
            Assert.Contains(100, fake.Children);
        }

        [Fact]
        public void AProcessThatAlreadyExistedWhenTheAttemptBeganIsNotClosed()
        {
            var fake = new Fake();
            var own = fake.Build();
            fake.Children.Add(7); // still starting from a previous attempt, handled by that attempt
            var before = own.Snapshot();

            Assert.Empty(own.CloseStartedSince(before));
            Assert.Empty(fake.Closed);
        }

        [Fact]
        public void AnAttemptAdoptedAfterItsTimeLimitIsNotClosed()
        {
            var fake = new Fake();
            var own = fake.Build();
            var before = own.Snapshot();
            fake.Children.Add(300);
            own.MarkAdopted(300);

            Assert.Empty(own.CloseStartedSince(before));
        }

        [Fact]
        public void OnlyChildrenOfThisProcessAreEverListed()
        {
            // The real lister asks Windows for the processes whose parent is this process: a TIA
            // Portal the engineer opened is not a child of the server and can never be returned.
            var own = OwnPortalProcesses.ForCurrentProcess();
            Assert.Empty(own.Snapshot());
        }
    }
}
