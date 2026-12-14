using System;
using System.Collections.Generic;
using System.IO;
using Siemens.Engineering;
using Siemens.Engineering.Compiler;
using Siemens.Engineering.HW.Features;
using Siemens.Engineering.SW;
using Siemens.Engineering.SW.Blocks;

namespace PlcMcp.Tia
{
    /// <summary>The block operations of <see cref="OpennessEngine"/> (C5).</summary>
    internal sealed partial class OpennessEngine : ITiaBlockEngine
    {
        public IReadOnlyList<TiaBlockInfo> ListBlocks(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            var blocks = new List<TiaBlockInfo>();
            foreach (var block in AllBlocks(Software().BlockGroup))
            {
                blocks.Add(new TiaBlockInfo(
                    block.Name, block.GetType().Name, block.ProgrammingLanguage.ToString(), block.Number, block.IsConsistent));
            }
            return (IReadOnlyList<TiaBlockInfo>)blocks;
        });

        public void ExportBlock(string projectPath, string blockName, string xmlFile) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            FindBlock(blockName).Export(new FileInfo(xmlFile), ExportOptions.WithDefaults);
            return true;
        });

        public void ImportBlock(string projectPath, string xmlFile) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            Software().BlockGroup.Blocks.Import(new FileInfo(xmlFile), ImportOptions.Override);
            return true;
        });

        public void CreateInstanceDb(string projectPath, string functionBlock, string dbName) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            Software().BlockGroup.Blocks.CreateInstanceDB(dbName, true, 1, functionBlock);
            return true;
        });

        public string ControllerName(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            // "OrderNumber:6ES7 511-1AK02-0AB0/V2.9" -> the article number.
            var identifier = Cpu.TypeIdentifier ?? "";
            var article = identifier.StartsWith("OrderNumber:", StringComparison.Ordinal) ? identifier.Substring(12) : identifier;
            var slash = article.IndexOf('/');
            return slash < 0 ? article : article.Substring(0, slash);
        });

        void ITiaBlockEngine.Save(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            Project.Save();
            return true;
        });

        public IReadOnlyList<string> CompileTree(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            var lines = new List<string>();
            foreach (var result in CompileAll())
            {
                lines.Add($"result: {result.State}, errors {result.ErrorCount}, warnings {result.WarningCount}");
                Tree(result.Messages, 0, lines);
            }
            return (IReadOnlyList<string>)lines;
        });

        private PlcSoftware Software() =>
            Cpu.GetService<SoftwareContainer>()?.Software as PlcSoftware
                ?? throw new InvalidOperationException("The CPU has no PLC software.");

        private PlcBlock FindBlock(string name)
        {
            foreach (var block in AllBlocks(Software().BlockGroup))
            {
                if (string.Equals(block.Name, name, StringComparison.OrdinalIgnoreCase))
                {
                    return block;
                }
            }
            throw new InvalidOperationException($"The PLC has no block named {name}.");
        }

        private static IEnumerable<PlcBlock> AllBlocks(PlcBlockGroup group)
        {
            foreach (var block in group.Blocks)
            {
                yield return block;
            }
            foreach (var child in group.Groups)
            {
                foreach (var block in AllBlocks(child))
                {
                    yield return block;
                }
            }
        }

        private static void Tree(CompilerResultMessageComposition messages, int depth, List<string> into)
        {
            foreach (CompilerResultMessage message in messages)
            {
                into.Add($"{depth} | {message.State} | path='{message.Path}' | {message.Description}");
                Tree(message.Messages, depth + 1, into);
            }
        }
    }
}
