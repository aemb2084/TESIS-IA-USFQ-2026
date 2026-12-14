using System;
using System.Globalization;
using System.Linq;
using System.Xml.Linq;

namespace PlcMcp.Tia
{
    /// <summary>
    /// One network inside the SimaticML of a block. Openness has no call to replace a network:
    /// the block is exported, one compile unit is substituted in its XML and the block is
    /// imported again (measured in TESIS-TASK-C4-FACTIBILIDAD). Nothing else of the XML is touched.
    /// </summary>
    public static class SimaticMlNetworks
    {
        private const string UnitName = "SW.Blocks.CompileUnit";

        private static readonly XNamespace Flg = "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        /// <summary>A copy of the network <paramref name="index"/> (from 1) of a block.</summary>
        public static XElement Unit(XDocument block, int index)
        {
            var units = block.Descendants(UnitName).ToList();
            if (index < 1 || index > units.Count)
            {
                throw new ArgumentOutOfRangeException(nameof(index), index, $"The block has {units.Count} networks.");
            }
            return new XElement(units[index - 1]);
        }

        /// <summary>
        /// Replaces the network <paramref name="index"/> (from 1) of <paramref name="target"/> with
        /// a copy of <paramref name="unit"/>. The objects of the new network get identifiers that
        /// the document does not use; every other network keeps its XML as it was.
        /// </summary>
        public static void Replace(XDocument target, int index, XElement unit)
        {
            var units = target.Descendants(UnitName).ToList();
            if (index < 1 || index > units.Count)
            {
                throw new ArgumentOutOfRangeException(nameof(index), index, $"The block has {units.Count} networks.");
            }
            var old = units[index - 1];
            var replacement = new XElement(unit);
            var kept = target.Descendants().Attributes("ID").Where(id => !old.DescendantsAndSelf().Contains(id.Parent));
            var next = kept.Select(id => int.Parse((string)id, NumberStyles.HexNumber, CultureInfo.InvariantCulture)).DefaultIfEmpty(0).Max() + 1;
            foreach (var id in replacement.DescendantsAndSelf().Attributes("ID").ToList())
            {
                id.Value = (next++).ToString("X", CultureInfo.InvariantCulture);
            }
            old.ReplaceWith(replacement);
        }

        /// <summary>
        /// A copy of a network written for a function block whose operands are global tags
        /// instead of variables of the block: the form a network of an OB needs.
        /// </summary>
        public static XElement Global(XElement unit)
        {
            var copy = new XElement(unit);
            foreach (var access in copy.Descendants(Flg + "Access"))
            {
                if ((string)access.Attribute("Scope") == "LocalVariable")
                {
                    access.SetAttributeValue("Scope", "GlobalVariable");
                }
            }
            return copy;
        }
    }
}
