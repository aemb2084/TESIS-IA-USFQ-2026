using System;
using System.Linq;
using System.Xml.Linq;
using PlcMcp.Common.Ladder;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C4-FACTIBILIDAD: replacing one compile unit in the SimaticML of a block, without
    /// TIA Portal. That TIA Portal imports the result is a platform test.
    /// </summary>
    public class SimaticMlNetworksTests
    {
        private static readonly XNamespace Flg = "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        private static XDocument Written(string fixture)
        {
            var result = new SimaticMlWriter().Write(SimaticMlWriterTests.Fixture(fixture));
            Assert.Empty(result.Errors);
            return XDocument.Parse(result.Text!);
        }

        private static string[] Units(XDocument document) =>
            document.Descendants("SW.Blocks.CompileUnit").Select(unit => unit.ToString()).ToArray();

        [Fact]
        public void GivenABlockOfThreeNetworks_WhenTheSecondIsReplaced_ThenTheOtherTwoAreUntouched()
        {
            var target = Written("temporizador");
            var before = Units(target);
            var replacement = SimaticMlNetworks.Unit(Written("contador"), 1);

            SimaticMlNetworks.Replace(target, 2, replacement);

            var after = Units(target);
            Assert.Equal(3, after.Length);
            Assert.Equal(before[0], after[0]);
            Assert.Equal(before[2], after[2]);
            Assert.NotEqual(before[1], after[1]);
            Assert.Equal(
                replacement.Descendants(Flg + "FlgNet").Single().ToString(),
                target.Descendants("SW.Blocks.CompileUnit").ElementAt(1).Descendants(Flg + "FlgNet").Single().ToString());
        }

        [Fact]
        public void GivenAReplacedNetwork_WhenTheDocumentIsRead_ThenEveryObjectIdIsUnique()
        {
            var target = Written("temporizador");

            SimaticMlNetworks.Replace(target, 2, SimaticMlNetworks.Unit(Written("contador"), 1));

            var ids = target.Descendants().Attributes("ID").Select(id => (string)id).ToList();
            Assert.Equal(ids.Count, ids.Distinct(StringComparer.OrdinalIgnoreCase).Count());
        }

        [Theory]
        [InlineData(0)]
        [InlineData(4)]
        public void GivenAnIndexOutsideTheBlock_WhenReplacing_ThenItIsRejectedAndNothingChanges(int index)
        {
            var target = Written("temporizador");
            var before = target.ToString();

            Assert.Throws<ArgumentOutOfRangeException>(
                () => SimaticMlNetworks.Replace(target, index, SimaticMlNetworks.Unit(Written("contador"), 1)));
            Assert.Equal(before, target.ToString());
        }

        [Fact]
        public void GivenANetworkWrittenForAFunctionBlock_WhenItIsMadeGlobal_ThenItsOperandsAreGlobalTags()
        {
            var unit = SimaticMlNetworks.Global(SimaticMlNetworks.Unit(Written("arranque_paro"), 1));

            var scopes = unit.Descendants(Flg + "Access").Select(access => (string)access.Attribute("Scope")).Distinct().ToList();
            Assert.Equal(new[] { "GlobalVariable" }, scopes);
        }
    }
}
