using System.Collections.Generic;

namespace PlcMcp.Tia
{
    /// <summary>One block of the PLC software, without any Openness type.</summary>
    public sealed class TiaBlockInfo
    {
        public TiaBlockInfo(string name, string kind, string language, int number, bool consistent = true)
        {
            Name = name;
            Kind = kind;
            Language = language;
            Number = number;
            Consistent = consistent;
        }

        /// <summary>False when the block does not compile: Openness cannot export it.</summary>
        public bool Consistent { get; }

        public string Name { get; }

        /// <summary>The Openness type of the block: OB, FB, FC, InstanceDB, GlobalDB…</summary>
        public string Kind { get; }

        /// <summary>The programming language as Openness names it: LAD, FBD, SCL, DB…</summary>
        public string Language { get; }

        public int Number { get; }

        public override string ToString() => $"{Name} [{Kind}{Number}, {Language}]";
    }

    /// <summary>
    /// The block operations of TIA Portal that C5 needs. Every call opens the project first if
    /// it is not the open one. The real implementation talks to Openness.
    /// </summary>
    public interface ITiaBlockEngine
    {
        IReadOnlyList<TiaBlockInfo> ListBlocks(string projectPath);

        /// <summary>Exports a block as SimaticML; the file must not exist.</summary>
        void ExportBlock(string projectPath, string blockName, string xmlFile);

        /// <summary>Imports a SimaticML block, replacing a block of the same name.</summary>
        void ImportBlock(string projectPath, string xmlFile);

        /// <summary>Creates the instance DB of a function block, with an automatic number.</summary>
        void CreateInstanceDb(string projectPath, string functionBlock, string dbName);

        /// <summary>Catalog reference of the CPU of the project; empty when it has none.</summary>
        string ControllerName(string projectPath);

        /// <summary>Saves the project, so that another session finds what was imported.</summary>
        void Save(string projectPath);

        /// <summary>
        /// Compiles the CPU and returns the whole message tree, one line per node:
        /// depth, state, path and description. For measurements; compile_project keeps the leaves.
        /// </summary>
        IReadOnlyList<string> CompileTree(string projectPath);
    }
}
